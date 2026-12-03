"""Cooperative ownership of one local run. The lock inode lives with the database."""

import fcntl
import os
import stat
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class Conflict(ValueError):
    """The requested mutation cannot be applied safely."""


_held: set[int] = set()


def _release_in_child() -> None:
    for fd in _held:
        os.close(fd)
    _held.clear()


os.register_at_fork(after_in_child=_release_in_child)


class Owner:
    def __init__(self, directory: Path, *, directory_fd: int | None = None) -> None:
        self._directory_fd = directory_fd
        self.executing = False
        self.directory = directory
        self.holder: tuple[int, int] | None = None

    @contextmanager
    def hold(self) -> Iterator[None]:
        identity = (os.getpid(), threading.get_ident())
        if self.holder == identity:
            yield
            return
        directory = (
            os.open(self.directory, os.O_DIRECTORY | os.O_NOFOLLOW)
            if self._directory_fd is None
            else os.dup(self._directory_fd)
        )
        try:
            parent = os.fstat(directory)
            if parent.st_uid != os.getuid() or parent.st_mode & 0o022:
                raise Conflict("Unsafe run directory")
            fd = os.open(
                ".run.lock",
                os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                0o600,
                dir_fd=directory,
            )
            try:
                info = os.fstat(fd)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or info.st_uid != os.getuid()
                    or info.st_mode & 0o077
                ):
                    raise Conflict("Unsafe run lock")
                _held.add(fd)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise Conflict("Run is busy") from None
                self.holder = identity
                try:
                    yield
                finally:
                    self.holder = None
            finally:
                if os.getpid() == identity[0]:
                    _held.discard(fd)
                    os.close(fd)
        finally:
            os.close(directory)
