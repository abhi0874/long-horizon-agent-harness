"""Map opaque run handles to pinned private directories. All inputs are local OS entries."""

import ctypes
import errno
import os
import shutil
import sqlite3
import stat
import sys
import tempfile
from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path

from ..command_service import create_run
from ..ownership import Conflict, Owner
from ..repository import Repository
from ..safety import Credentials
from ..state import digest
from ..workspace import Workspace
from .contracts import Create, Missing, Overloaded

DIR = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW


def publish_directory(fd: int, staging: str, destination: str) -> None:
    """Publish without replacing even an empty directory created by a racing CLI."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename, flag = libc.renameatx_np, 4  # RENAME_EXCL
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        rename, flag = libc.renameat2, 1  # RENAME_NOREPLACE
    else:
        raise OSError("Exclusive directory publication unavailable")
    rename.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    rename.restype = ctypes.c_int
    if rename(fd, os.fsencode(staging), fd, os.fsencode(destination), flag) != 0:
        error = ctypes.get_errno()
        if error in {errno.EEXIST, errno.ENOTEMPTY}:
            raise Conflict("Submission directory already exists")
        raise OSError(error, "Directory publication failed")


def anchor(fd: int) -> Path:
    info = os.fstat(fd)
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise Conflict("Unsafe private directory")
    path = Path(
        f"/.vol/{info.st_dev}/{info.st_ino}"
        if sys.platform == "darwin"
        else f"/proc/self/fd/{fd}"
    )
    if not os.path.samestat(path.stat(), info):
        raise Conflict("Directory identity unavailable")
    return path


def regular(fd: int, name: str, optional: bool = False) -> int:
    try:
        s = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        if optional:
            return 0
        raise
    if (
        not stat.S_ISREG(s.st_mode)
        or s.st_nlink != 1
        or s.st_uid != os.getuid()
        or s.st_mode & 0o022
        or s.st_dev != os.fstat(fd).st_dev
    ):
        raise Conflict("Unsafe store member")
    return s.st_ino


@dataclass(frozen=True)
class Entry:
    name: str
    device: int
    inode: int
    db: int
    blobs: int
    run_id: str

    @property
    def key(self) -> str:
        return digest([self.device, self.inode, self.db, self.blobs, self.run_id])


class Catalog:
    def __init__(self, root: Path, creds: Credentials, ceiling: int = 500) -> None:
        if not 1 <= ceiling <= 500:
            raise ValueError("Catalog ceiling must be between 1 and 500")
        self.ceiling = ceiling
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.fd = os.open(root, DIR)
        try:
            self.root = anchor(self.fd)
        except BaseException:
            os.close(self.fd)
            raise
        self.creds = creds

    def close(self) -> None:
        os.close(self.fd)

    @contextmanager
    def pinned(self, name: str) -> Iterator[tuple[Path, int, int, int]]:
        if "/" in name or name in (".", ".."):
            raise Missing
        fd = os.open(name, DIR, dir_fd=self.fd)
        try:
            path = anchor(fd)
            if os.fstat(fd).st_dev != os.fstat(self.fd).st_dev:
                raise Conflict("Mounted run")
            db = regular(fd, "state.db")
            for n in ("state.db-wal", "state.db-shm", ".run.lock", "state.db-journal"):
                regular(fd, n, True)
            bfd = os.open("blobs", DIR, dir_fd=fd)
            try:
                anchor(bfd)
                if os.fstat(bfd).st_dev != os.fstat(fd).st_dev:
                    raise Conflict("Mounted blobs")
                yield path, fd, db, bfd
            finally:
                os.close(bfd)
        finally:
            os.close(fd)

    def identify(self, name: str) -> Entry:
        with (
            self.pinned(name) as (path, fd, db, bfd),
            closing(Repository(path / "state.db", self.creds, readonly=True)) as repo,
        ):
            st = os.fstat(fd)
            entry = Entry(
                name, st.st_dev, st.st_ino, db, os.fstat(bfd).st_ino, repo.run().id
            )
            if regular(fd, "state.db") != db:
                raise Conflict("Replaced database")
            return entry

    def discover(self, *, overview: bool = False) -> tuple[list[Entry], int]:
        found: dict[str, Entry] = {}
        duplicates: set[str] = set()
        excluded = 0
        # scandir(fd) shares the directory offset. Open a fresh description for each reader.
        with ExitStack() as scan:
            scan_fd = os.open(".", DIR, dir_fd=self.fd)
            scan.callback(os.close, scan_fd)
            it = scan.enter_context(os.scandir(scan_fd))
            for member in it:
                if member.name.startswith("."):
                    continue
                if len(found) + excluded >= self.ceiling:
                    if overview:
                        excluded += 1
                        continue
                    # An incomplete catalog cannot establish run-ID uniqueness.
                    raise Overloaded("Catalog limit reached")
                try:
                    entry = self.identify(member.name)
                except (OSError, ValueError, sqlite3.DatabaseError):
                    excluded += 1
                    continue
                if entry.run_id in found:
                    duplicates.add(entry.run_id)
                    excluded += 1
                else:
                    found[entry.run_id] = entry
        return [e for k, e in found.items() if k not in duplicates], excluded + len(
            duplicates
        )

    def lookup(self, key: str) -> Entry:
        return (
            next((e for e in self.discover()[0] if e.key == key), None)
            or self.missing()
        )

    def missing(self) -> Entry:
        raise Missing

    @contextmanager
    def opened(
        self, e: Entry, *, writer: bool = False
    ) -> Iterator[tuple[Repository, Workspace]]:
        with self.pinned(e.name) as (path, fd, db, bfd), ExitStack() as stack:
            if (os.fstat(fd).st_dev, os.fstat(fd).st_ino, db, os.fstat(bfd).st_ino) != (
                e.device,
                e.inode,
                e.db,
                e.blobs,
            ):
                raise Conflict("Replaced store")
            owner = Owner(path, directory_fd=fd)
            stack.enter_context(owner.hold() if writer else nullcontext())
            repo = stack.enter_context(
                closing(
                    Repository(
                        path / "state.db", self.creds, readonly=not writer, owner=owner
                    )
                )
            )
            if repo.run().id != e.run_id or regular(fd, "state.db") != db:
                raise Conflict("Replaced database")
            work = stack.enter_context(closing(Workspace.from_directory_fd(bfd)))
            yield repo, work

    def submit(self, c: Create) -> tuple[Entry, bool]:
        name = c.request_id
        token = digest(c.model_dump(mode="json"))
        if self.creds.redact(c.model_dump(mode="json")) != c.model_dump(mode="json"):
            raise ValueError("Sensitive submission")
        with Owner(self.root, directory_fd=self.fd).hold():
            if (self.root / name).exists():
                with self.pinned(name) as (_, fd, _, _):
                    regular(fd, ".submission")
                    with os.fdopen(
                        os.open(".submission", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd),
                        "rb",
                    ) as f:
                        if f.read(65) != token.encode():
                            raise Conflict("Request changed")
                entry = self.identify(name)
                return self.lookup(entry.key), False
            entries, excluded = self.discover()
            if len(entries) + excluded >= self.ceiling:
                raise Overloaded()
            tmp = Path(tempfile.mkdtemp(prefix=".create-", dir=self.root))
            try:
                create_run(
                    tmp,
                    c.config.domain(),
                    self.creds,
                    c.goal,
                    c.target,
                    c.policy.allow,
                    c.policy.require_approval,
                    c.subtasks,
                    c.policy.fetch_prefix,
                    c.policy.delegations,
                    staged=True,
                )
                with (tmp / ".submission").open("xb") as f:
                    f.write(token.encode())
                    f.flush()
                    os.fsync(f.fileno())
                dfd = os.open(tmp, DIR)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
                publish_directory(self.fd, tmp.name, name)
                os.fsync(self.fd)
            finally:
                if tmp.exists():
                    shutil.rmtree(tmp)
            return self.identify(name), True
