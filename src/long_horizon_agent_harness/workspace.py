"""Logical workspace paths resolve through a committed manifest into private blobs."""

import fcntl
import hashlib
import os
import re
import stat
import unicodedata
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from .state import Artifact, digest

FILE_LIMIT = 1 << 20
WORKSPACE_LIMIT = 64 << 20
HEX = re.compile(r"[0-9a-f]{64}")


class ToolFailure(ValueError):
    """A bounded public diagnostic."""


def parts(path: str) -> tuple[str, ...]:
    items = tuple(path.split("/"))
    if (
        len(path) > 1024
        or len(items) > 32
        or any(
            not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,119}", item)
            for item in items
        )
    ):
        raise ToolFailure("Invalid workspace path")
    return items


class Workspace:
    """Host selects a private, existing blob directory with trusted ancestors."""

    def __init__(self, root: Path) -> None:
        self._fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
        self._validate_directory()

    @classmethod
    def from_directory_fd(cls, fd: int) -> "Workspace":
        work = cls.__new__(cls)
        work._fd = os.dup(fd)
        work._validate_directory()
        return work

    def _validate_directory(self) -> None:
        st = os.fstat(self._fd)
        if (
            not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.getuid()
            or st.st_mode & 0o077
        ):
            self.close()
            raise ToolFailure("Workspace store must be private")

    def close(self) -> None:
        os.close(self._fd)

    def read(self, artifact: Artifact) -> bytes:
        parts(artifact.path)
        if not HEX.fullmatch(artifact.digest) or artifact.size > FILE_LIMIT:
            raise ToolFailure("Invalid artifact metadata")
        fd = os.open(
            artifact.digest,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=self._fd,
        )
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_size != artifact.size
            ):
                raise ToolFailure("Invalid blob")
            data = stream.read(FILE_LIMIT + 1)
            if (
                len(data) != artifact.size
                or hashlib.sha256(data).hexdigest() != artifact.digest
            ):
                raise ToolFailure("Blob verification failed")
            return data

    @contextmanager
    def _temp(self) -> Iterator[tuple[int, str]]:
        name = ".pending-" + uuid.uuid4().hex
        fd = os.open(
            name,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
            0o600,
            dir_fd=self._fd,
        )
        try:
            yield fd, name
        finally:
            os.close(fd)
            try:
                os.unlink(name, dir_fd=self._fd)
            except FileNotFoundError:
                pass

    def discard_staging(self) -> None:
        for name in os.listdir(self._fd):
            if re.fullmatch(r"\.pending-[a-f0-9]{32}", name):
                os.unlink(name, dir_fd=self._fd)
        os.fsync(self._fd)

    @staticmethod
    def desired(
        path: str, data: bytes, expected: str | None, manifest: Sequence[Artifact]
    ) -> Artifact:
        parts(path)
        if len(data) > FILE_LIMIT:
            raise ToolFailure("File size limit exceeded")
        files = {a.path: a for a in manifest}
        old = files.get(path)
        artifact = Artifact(
            path=path,
            digest=hashlib.sha256(data).hexdigest(),
            size=len(data),
            media_type="text/plain",
        )
        if old != artifact and (old.digest if old else None) != expected:
            raise ToolFailure("Publication precondition failed")
        files[path] = artifact
        names = {unicodedata.normalize("NFC", p).casefold() for p in files}
        if len(names) != len(files) or any(
            "/".join(p.split("/")[:i]) in names
            for p in names
            for i in range(1, len(p.split("/")))
        ):
            raise ToolFailure("Conflicting workspace paths")
        if len(files) > 256 or sum(a.size for a in files.values()) > WORKSPACE_LIMIT:
            raise ToolFailure("Workspace limit exceeded")
        return artifact

    @contextmanager
    def _space(self, size: int) -> Iterator[None]:
        fcntl.flock(self._fd, fcntl.LOCK_EX)
        try:
            with os.scandir(self._fd) as entries:
                used = sum(e.stat(follow_symlinks=False).st_size for e in entries)
            if used + size > WORKSPACE_LIMIT:
                raise ToolFailure("Blob storage limit exceeded")
            yield
        finally:
            fcntl.flock(self._fd, fcntl.LOCK_UN)

    def receipt(
        self,
        attempt: str,
        operation: str,
        artifact: Artifact,
        manifest: Sequence[Artifact],
        *,
        create: bool,
    ) -> bool:
        """Bind both manifests and the verified blob to this immutable attempt."""
        if not HEX.fullmatch(attempt) or not HEX.fullmatch(operation):
            raise ToolFailure("Invalid publication identity")
        entries = {a.path: a.model_dump() for a in manifest}
        before = digest([entries[p] for p in sorted(entries)])
        entries[artifact.path] = artifact.model_dump()
        after = digest([entries[p] for p in sorted(entries)])
        proof = digest(
            [1, attempt, operation, before, after, artifact.model_dump()]
        ).encode()
        name = ".receipt-" + attempt
        try:
            fd = os.open(
                name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self._fd
            )
        except FileNotFoundError:
            if not create:
                return False
            with self._space(len(proof)), self._temp() as (fd, tmp):
                if os.write(fd, proof) != len(proof):
                    raise ToolFailure("Incomplete publication receipt") from None
                os.fsync(fd)
                os.replace(tmp, name, src_dir_fd=self._fd, dst_dir_fd=self._fd)
        else:
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or stream.read(65) != proof
                ):
                    raise ToolFailure("Publication receipt mismatch")
        self.confirm(artifact)
        return True

    def confirm(self, artifact: Artifact) -> None:
        self.read(artifact)
        os.fsync(self._fd)

    def publish(
        self, path: str, data: bytes, expected: str | None, manifest: Sequence[Artifact]
    ) -> Artifact:
        artifact = self.desired(path, data, expected, manifest)
        try:
            self.read(artifact)
        except FileNotFoundError:
            with self._space(len(data)):
                with self._temp() as (fd, name):
                    with os.fdopen(fd, "wb", closefd=False) as stream:
                        stream.write(data)
                        stream.flush()
                        os.fsync(fd)
                    os.replace(
                        name, artifact.digest, src_dir_fd=self._fd, dst_dir_fd=self._fd
                    )
        os.fsync(self._fd)
        self.read(artifact)
        return artifact
