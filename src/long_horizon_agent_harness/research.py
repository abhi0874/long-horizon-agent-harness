"""Scoped research observations. Search hits and page text carry no authority."""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from collections import OrderedDict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote, unquote, urljoin, urlsplit
from xml.etree import ElementTree as ET

import httpx
from pydantic import Field

from .fetch import Code, FetchError, Hop, Page, canonical_url, live_hop, read_page
from .safety import Credentials
from .state import Digest, Record, digest

Source = Literal["wikipedia", "arxiv", "github"]
SOURCES: dict[str, Source] = {
    "search_wikipedia": "wikipedia",
    "search_arxiv": "arxiv",
    "search_github": "github",
}
ENDPOINTS = {
    "wikipedia": "https://en.wikipedia.org/w/api.php",
    "arxiv": "https://export.arxiv.org/api/query",
    "github": "https://api.github.com/search/repositories",
}


class Search(Record):
    query: Annotated[
        str, Field(min_length=1, max_length=192, pattern=r"^[\p{L}\p{N} ._:-]+$")
    ]
    limit: int = Field(default=5, ge=1, le=10)


class Fetch(Record):
    url: Annotated[str, Field(min_length=1, max_length=2048)]


class Hit(Record):
    title: Annotated[str, Field(min_length=1, max_length=256)]
    url: Annotated[str, Field(max_length=2048)]
    snippet: Annotated[str, Field(max_length=512)] = ""


class Evidence(Record):
    truncated: bool = False
    classification: Literal["untrusted"] = "untrusted"
    source: Literal["wikipedia", "arxiv", "github", "page"]
    url: str
    retrieved_at: datetime
    source_hash: Digest
    fetch_log_ref: Digest
    text: Annotated[str, Field(max_length=32768)] = ""
    hits: tuple[Hit, ...] = Field(default=(), max_length=10)


class Problem(Record):
    code: Code
    http_status: int | None = None


class Recording(Record):
    hop: Hop
    media: str
    body: str = Field(max_length=65536)
    retrieved_at: datetime


class Corpus(Record):
    version: Literal[1]
    records: tuple[Recording, ...] = Field(max_length=100)


def params(source: Source, args: Search) -> dict[str, str]:
    if source == "github":
        return {"q": args.query, "per_page": str(args.limit)}
    if source == "arxiv":
        return {"search_query": "all:" + args.query, "max_results": str(args.limit)}
    return {
        "action": "query",
        "format": "json",
        "list": "search",
        "srsearch": args.query,
        "srlimit": str(args.limit),
        "srprop": "",
    }


def clean(text: str, credentials: Credentials, limit: int) -> str:
    safe = "".join(
        c for c in text if c in "\n\t" or not unicodedata.category(c).startswith("C")
    )
    return credentials.scrub_text(safe)[:limit]


def hits(
    source: Source, body: str, limit: int, credentials: Credentials
) -> tuple[Hit, ...]:
    rows: list[tuple[str, str, str]] = []
    if source == "arxiv":
        # Parse bounded UTF-8 text only. Atom requires no custom entities or DTD.
        if "<!" in body or "\x00" in body:
            raise FetchError("invalid_response")
        atom = "{http://www.w3.org/2005/Atom}"
        feed = ET.fromstring(body)
        if feed.tag != atom + "feed":
            raise FetchError("invalid_response")
        for entry in feed.findall(atom + "entry")[:limit]:
            ident = entry.findtext(atom + "id", "")
            match = re.fullmatch(r"https?://arxiv\.org/abs/([A-Za-z0-9.\-/]+)", ident)
            if not match:
                raise FetchError("invalid_response")
            rows.append(
                (
                    entry.findtext(atom + "title", ""),
                    "https://arxiv.org/abs/" + match[1],
                    entry.findtext(atom + "summary", ""),
                )
            )
    else:
        data = json.loads(body)
        items = data["items"] if source == "github" else data["query"]["search"]
        if not isinstance(items, list):
            raise FetchError("invalid_response")
        for item in items[:limit]:
            if source == "wikipedia":
                title = item["title"]
                rows.append(
                    (
                        title,
                        "https://en.wikipedia.org/wiki/"
                        + quote(title.replace(" ", "_")),
                        "",
                    )
                )
            else:
                name = item["full_name"]
                if not re.fullmatch(r"[\w.-]+/[\w.-]+", name):
                    raise FetchError("invalid_response")
                rows.append(
                    (name, "https://github.com/" + name, item.get("description") or "")
                )
    result = []
    for title, url, snippet in rows:
        if not isinstance(title, str) or not isinstance(snippet, str):
            raise FetchError("invalid_response")
        if credentials.scrub_text(unquote(url)) != unquote(url):
            raise FetchError("policy")
        result.append(
            Hit(
                title=clean(" ".join(title.split()), credentials, 256),
                url=canonical_url(url),
                snippet=clean(snippet, credentials, 512),
            )
        )
    return tuple(result)


class Research:
    """One instance per serial run, with an immutable operator-selected scope."""

    def __init__(
        self,
        credentials: Credentials,
        scope: tuple[str, ...] = (),
        denied_networks: tuple[str, ...] = (),
        denied_hosts: tuple[str, ...] = (),
        *,
        corpus: Corpus | None = None,
    ) -> None:
        self.credentials = credentials
        self._scope = tuple(canonical_url(url) for url in scope)
        self._denied = denied_networks
        self._hosts = frozenset(h.lower() for h in denied_hosts)
        self._cache: OrderedDict[str, tuple[float, Evidence]] = OrderedDict()
        self._next: dict[str, float] = {}
        self._cooldown: dict[str, float] = {}
        self._records = (
            None
            if corpus is None
            else {digest(r.hop.model_dump()): r for r in corpus.records}
        )
        if corpus is not None and len(self._records or {}) != len(corpus.records):
            raise ValueError("Duplicate fixture")

    @classmethod
    def frozen(
        cls,
        path: Path,
        expected_hash: str,
        credentials: Credentials,
        scope: tuple[str, ...],
    ) -> Research:
        with path.open("rb") as f:
            data = f.read((1 << 20) + 1)
        if len(data) > 1 << 20 or hashlib.sha256(data).hexdigest() != expected_hash:
            raise FetchError("invalid_response")
        return cls(credentials, scope, corpus=Corpus.model_validate_json(data))

    def authorize(self, url: str, endpoint: str | None) -> str:
        decoded = unquote(url)
        url = canonical_url(url)
        if (
            self.credentials.scrub_text(decoded) != decoded
            or self.credentials.scrub_text(unquote(url)) != unquote(url)
            or urlsplit(url).hostname in self._hosts
        ):
            raise FetchError("policy")
        if endpoint is not None:
            permitted = url == endpoint
        else:
            permitted = any(
                url == rule or (rule.endswith("/") and url.startswith(rule))
                for rule in self._scope
            )
        if not permitted:
            raise FetchError("policy")
        return url

    def validate(self, name: str, args: Search | Fetch) -> None:
        if isinstance(args, Fetch):
            if name != "fetch_url":
                raise FetchError("policy")
            self.authorize(args.url, None)
        else:
            if (
                name not in SOURCES
                or not args.query.strip()
                or self.credentials.scrub_text(args.query) != args.query
            ):
                raise FetchError("policy")
            self.authorize(ENDPOINTS[SOURCES[name]], ENDPOINTS[SOURCES[name]])

    def _get(self, hop: Hop, deadline: float) -> tuple[Page, datetime]:
        if self._records is not None:
            rec = self._records.get(digest(hop.model_dump()))
            if rec is None:
                raise FetchError("fixture_missing")
            if rec.media not in hop.types or rec.retrieved_at.utcoffset() is None:
                raise FetchError("invalid_response")
            response = httpx.Response(
                200,
                headers={"content-type": rec.media},
                stream=httpx.ByteStream(rec.body.encode()),
            )
            try:
                return read_page(response, hop.types), rec.retrieved_at
            finally:
                response.close()
        host = urlsplit(hop.url).hostname or ""
        now = time.monotonic()
        if self._cooldown.get(host, 0) > now:
            raise FetchError("rate_limited")
        wait = self._next.get(host, 0) - now
        if wait > 0:
            if now + wait >= deadline:
                raise FetchError("rate_limited")
            time.sleep(wait)
        now = time.monotonic()
        self._next[host] = now + {"api.github.com": 6, "export.arxiv.org": 3}.get(
            host, 1
        )
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise FetchError("timeout")
        page = live_hop(hop, remaining)
        if page.error == "rate_limited":
            self._cooldown[host] = time.monotonic() + (page.retry_after or 60)
        return page, datetime.now(UTC)

    def run(
        self,
        name: str,
        args: Search | Fetch,
        attempt: str,
        remaining: float,
        *,
        delegation_scope: str | None = None,
    ) -> Evidence:
        deadline = time.monotonic() + min(10, remaining)
        self.validate(name, args)
        source: Source | None = None
        endpoint = None
        types: tuple[str, ...] = ("text/plain", "text/html")
        query = {}
        if isinstance(args, Fetch):
            url = canonical_url(args.url)
        else:
            source = SOURCES[name]
            url = endpoint = ENDPOINTS[source]
            query = params(source, args)
            types = (
                ("application/atom+xml",)
                if source == "arxiv"
                else ("application/json",)
            )
        key = digest((name, args.model_dump(), delegation_scope))
        cached = self._cache.get(key)
        if time.monotonic() >= deadline:
            raise FetchError("timeout")
        if cached and cached[0] > time.monotonic():
            self._cache.move_to_end(key)
            return cached[1]
        visited: set[str] = set()
        for _ in range(4):
            url = self.authorize(url, endpoint)
            if url in visited:
                raise FetchError("policy")
            visited.add(url)
            page, timestamp = self._get(
                Hop(url=url, params=query, types=types, denied_networks=self._denied),
                deadline,
            )
            if page.error:
                raise FetchError(page.error, page.status or None)
            if page.location and delegation_scope is not None:
                raise FetchError("policy")
            if page.location:
                loc = page.location
                if (
                    any(ord(c) <= 32 or ord(c) == 127 for c in loc)
                    or "\\" in loc
                    or loc.startswith("///")
                ):
                    raise FetchError("policy")
                try:
                    url = urljoin(url, loc)
                except ValueError:
                    raise FetchError("policy") from None
                continue
            if page.source_hash is None:
                raise FetchError("invalid_response")
            try:
                evidence = Evidence(
                    source=source or "page",
                    url=url,
                    retrieved_at=timestamp,
                    source_hash=page.source_hash,
                    truncated=page.truncated,
                    fetch_log_ref=attempt,
                    hits=hits(source, page.body, args.limit, self.credentials)
                    if source and isinstance(args, Search)
                    else (),
                    text="" if source else clean(page.body, self.credentials, 32768),
                )
            except (
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                RecursionError,
                ET.ParseError,
            ):
                raise FetchError("invalid_response") from None
            if time.monotonic() >= deadline:
                raise FetchError("timeout")
            if self._records is not None:
                return evidence
            self._cache[key] = (time.monotonic() + 300, evidence)
            self._cache.move_to_end(key)
            if len(self._cache) > 32:
                self._cache.popitem(last=False)
            return evidence
        raise FetchError("policy")
