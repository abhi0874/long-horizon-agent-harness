"""One bounded host-side HTTPS exchange. The parent authorizes each hop separately."""

import hashlib
import ipaddress
import logging
import re
import socket
import subprocess
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import ceil
from typing import Literal
from urllib.parse import quote, unquote, urlsplit

import httpcore
import httpx
from httpcore._backends.sync import SyncStream
from pydantic import Field

from .state import Digest, Record

LIMIT = 1 << 20
Code = Literal[
    "policy",
    "timeout",
    "rate_limited",
    "unavailable",
    "invalid_response",
    "size_limit",
    "content_type",
    "fixture_missing",
]


# Special-purpose allocations that can be reported as globally reachable.
_SPECIAL = tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "192.0.0.0/24",
        "192.31.196.0/24",
        "192.52.193.0/24",
        "192.88.99.0/24",
        "192.175.48.0/24",
        "2620:4f:8000::/48",
        "168.63.129.16/32",
    )
)


class FetchError(Exception):
    def __init__(self, code: Code, status: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def canonical_url(raw: str) -> str:
    # Inspect the original spelling before HTTPX can normalize away path segments.
    if (
        len(raw) > 2048
        or any(ord(c) <= 32 or ord(c) == 127 for c in raw)
        or any(c in raw for c in "\\?#")
    ):
        raise FetchError("policy")
    try:
        u = urlsplit(raw)
        if (
            not re.fullmatch(
                r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::443)?",
                u.netloc.lower(),
            )
            or u.scheme != "https"
        ):
            raise FetchError("policy")
        host = u.hostname or ""
        if host.endswith((".local", ".internal", ".localhost")) or host in {
            "metadata.google.internal",
            "metadata.azure.com",
        }:
            raise FetchError("policy")
        if re.search(r"%(?![0-9a-fA-F]{2})|%(?:2[fFeE]|5[cC])", u.path):
            raise FetchError("policy")
        path = unquote(u.path or "/", errors="strict")
        if (
            "//" in path
            or any(p in {".", ".."} for p in path.split("/"))
            or any(not (c.isalnum() or c in "/-_.~(),: !'&+") for c in path)
        ):
            raise FetchError("policy")
        return "https://" + host + quote(path, safe="/-_.~(),:")
    except (ValueError, UnicodeError):
        raise FetchError("policy") from None


class Hop(Record):
    url: str
    params: dict[str, str] = Field(default_factory=dict)
    types: tuple[str, ...]
    denied_networks: tuple[str, ...] = ()


class Page(Record):
    status: int
    location: str | None = Field(default=None, max_length=2048)
    retry_after: int | None = None
    media: str = ""
    source_hash: Digest | None = None
    body: str = Field(default="", max_length=LIMIT)
    truncated: bool = False
    error: Code | None = None


def public_address(raw: str, denied: tuple[str, ...]) -> str:
    try:
        addr = ipaddress.ip_address(raw)
        if "%" in raw:
            raise FetchError("policy")
        if isinstance(addr, ipaddress.IPv6Address):
            if addr.ipv4_mapped:
                addr = addr.ipv4_mapped
            elif (
                addr not in ipaddress.ip_network("2000::/3")
                or addr in ipaddress.ip_network("2001::/23")
                or addr in ipaddress.ip_network("2002::/16")
            ):
                raise FetchError("policy")
        if (
            not addr.is_global
            or addr.is_multicast
            or any(addr in net for net in _SPECIAL)
            or addr.is_reserved
            or any(addr in ipaddress.ip_network(net) for net in denied)
        ):
            raise FetchError("policy")
        return str(addr)
    except ValueError:
        raise FetchError("policy") from None


class PinnedBackend(httpcore.NetworkBackend):
    def __init__(self, host: str, ip: str) -> None:
        self.host = host
        self.ip = ip

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        if host != self.host or port != 443:
            raise FetchError("policy")
        # A numeric socket address avoids a second getaddrinfo in create_connection.
        sock = socket.socket(
            socket.AF_INET6 if ":" in self.ip else socket.AF_INET, socket.SOCK_STREAM
        )
        try:
            sock.settimeout(timeout)
            sock.connect((self.ip, port))
            peer = sock.getpeername()
            if (
                not isinstance(peer, tuple)
                or len(peer) < 2
                or peer[1] != port
                or public_address(peer[0], ()) != self.ip
            ):
                raise FetchError("policy")
        except BaseException:
            sock.close()
            raise
        return SyncStream(sock)


class PinnedTransport(httpx.HTTPTransport):
    # HTTPX 0.28's transport adapter exposes no network_backend constructor argument.
    # Retain its streaming and exception mapping over a single-use HTTP/1.1 pool.
    def __init__(self, host: str, ip: str) -> None:
        self._pool = httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            network_backend=PinnedBackend(host, ip),
            retries=0,
            max_connections=1,
        )


def read_page(response: httpx.Response, types: tuple[str, ...]) -> Page:
    status = response.status_code
    if status in {301, 302, 303, 307, 308}:
        location = response.headers.get("location", "")
        if not location or len(location) > 2048:
            raise FetchError("policy")
        return Page(status=status, location=location)
    if status == 429 or (
        status == 403
        and (
            response.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in response.headers
        )
    ):
        delay = response.headers.get("retry-after", "")
        if re.fullmatch(r"[0-9]{1,10}", delay):
            seconds = int(delay)
        else:
            try:
                seconds = max(
                    1,
                    ceil(
                        (
                            parsedate_to_datetime(delay) - datetime.now(UTC)
                        ).total_seconds()
                    ),
                )
            except (TypeError, ValueError, OverflowError):
                seconds = 60
        return Page(status=status, error="rate_limited", retry_after=seconds)
    if status != 200:
        raise FetchError("unavailable", status)
    mime = response.headers.get("content-type", "").lower().split(";")
    media = mime[0].strip()
    if media not in types or any(
        p.strip() not in {"charset=utf-8", 'charset="utf-8"'} for p in mime[1:]
    ):
        raise FetchError("content_type")
    # Accept identity only. No compressed input is ever handed to a decoder.
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise FetchError("content_type")
    length = response.headers.get("content-length")
    if length is not None and (
        not re.fullmatch(r"[0-9]{1,12}", length) or int(length) > LIMIT
    ):
        raise FetchError("size_limit")
    data = bytearray()
    for chunk in response.iter_raw():
        if len(data) + len(chunk) > LIMIT:
            raise FetchError("size_limit")
        data.extend(chunk)
    if length is not None and len(data) != int(length):
        raise FetchError("invalid_response")
    body = data.decode("utf-8", errors="strict")
    if media == "text/html":
        from trafilatura import extract

        body = (
            extract(body, fast=True, include_comments=False, include_links=False) or ""
        )
        if not body.strip():
            raise FetchError("invalid_response")
    truncated = media.startswith("text/") and len(body) > 32768
    if truncated:
        body = body[:32768]
    return Page(
        status=status,
        media=media,
        source_hash=hashlib.sha256(data).hexdigest(),
        truncated=truncated,
        body=body,
    )


def exchange(hop: Hop) -> Page:
    url = httpx.URL(canonical_url(hop.url), params=hop.params or None)
    answers = socket.getaddrinfo(url.host + ".", 443, type=socket.SOCK_STREAM)
    addresses = [public_address(str(a[4][0]), hop.denied_networks) for a in answers]
    if not addresses:
        raise FetchError("unavailable")
    with (
        httpx.Client(
            transport=PinnedTransport(url.host, addresses[0]),
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(3),
            headers={
                "User-Agent": "LongHorizonResearch/0.1",
                "Accept-Encoding": "identity",
                "Accept": ", ".join(hop.types),
            },
        ) as client,
        client.stream("GET", url) as response,
    ):
        return read_page(response, hop.types)


def live_hop(hop: Hop, seconds: float) -> Page:
    # The hard deadline includes the system resolver and local HTML parser.
    try:
        process = subprocess.run(
            [sys.executable, "-I", "-m", __name__],
            input=hop.model_dump_json().encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
            cwd="/",
            timeout=seconds,
            check=True,
        )
        return Page.model_validate_json(process.stdout)
    except subprocess.TimeoutExpired:
        raise FetchError("timeout") from None
    except (OSError, ValueError, subprocess.SubprocessError):
        raise FetchError("unavailable") from None


def _worker() -> None:
    logging.disable(logging.CRITICAL)
    try:
        page = exchange(Hop.model_validate_json(sys.stdin.buffer.read(16384)))
    except FetchError as exc:
        page = Page(status=exc.status or 0, error=exc.code)
    except (TimeoutError, httpx.TimeoutException):
        page = Page(status=0, error="timeout")
    except (OSError, httpx.HTTPError):
        page = Page(status=0, error="unavailable")
    except (ValueError, UnicodeError):
        page = Page(status=0, error="invalid_response")
    sys.stdout.write(page.model_dump_json())


if __name__ == "__main__":
    _worker()
