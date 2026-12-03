"""Session-bound continuations over versioned reads or frozen cross-run results."""

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..ownership import Conflict
from .contracts import Overloaded, Page


@dataclass
class Cursor:
    owner: str
    query: str
    revision: int | None
    expires: float
    offset: int
    catalog: list[Any] | None


class Pages:
    def __init__(self) -> None:
        self.cursors: dict[str, Cursor] = {}
        self.lock = threading.Lock()

    def read[T](
        self,
        source: list[T] | Callable[[int, int], list[T]],
        rev: int | None,
        owner: str,
        query: str,
        limit: int,
        token: str | None,
    ) -> Page[T]:
        with self.lock:
            now = time.monotonic()
            self.cursors = {k: v for k, v in self.cursors.items() if v.expires > now}
            offset = 0
            if token:
                v = self.cursors.get(token)
                if not v or (v.owner, v.query, v.revision) != (owner, query, rev):
                    raise Conflict("Stale cursor")
                offset = v.offset
                if v.catalog is not None:
                    source = v.catalog
            rows = (
                source(offset, limit + 1)
                if callable(source)
                else source[offset : offset + limit + 1]
            )
            next_cursor = None
            if len(rows) > limit:
                if len(self.cursors) >= 64:
                    raise Overloaded
                next_cursor = secrets.token_urlsafe(24)
                self.cursors[next_cursor] = Cursor(
                    owner,
                    query,
                    rev,
                    now + 30,
                    offset + limit,
                    source if rev is None and isinstance(source, list) else None,
                )
            return Page(items=rows[:limit], next=next_cursor, revision=rev)
