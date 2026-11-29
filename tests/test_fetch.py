import gzip
import io
import logging
import socket
import ssl
import subprocess
import sys
import time
from collections.abc import Iterator
from unittest.mock import Mock, patch

import httpx
import pytest

from long_horizon_agent_harness import fetch
from long_horizon_agent_harness.fetch import (
    LIMIT,
    FetchError,
    Hop,
    Page,
    canonical_url,
    exchange,
    live_hop,
    public_address,
    read_page,
)

HOST = "fixture.example"
PUBLIC = "8.8.8.8"
HOP = Hop(url=f"https://{HOST}/articles/test", types=("text/plain",))


@pytest.mark.parametrize(
    "raw",
    [
        "http://fixture.example/",
        "file:///doc",
        "https://127.0.0.1/",
        "https://2130706433/",
        "https://0x7f000001/",
        "https://0177.0.0.1/",
        "https://[::1]/",
        "https://[fe80::1%25en0]/",
        "https://user@fixture.example/",
        "https://fixture.example:444/",
        "https://fixture.example/../x",
        "https://fixture.example/a%2fb",
        "https://fixture.example/%252e",
        "https://fixture.example/path?query=value",
        "https://fixture.example/\\other",
        "https://metadata.google.internal/",
        "https://fixture.example/%00",
        "https://fixture.example/#anchor",
    ],
)
def test_unsafe_url(raw: str) -> None:
    with pytest.raises(FetchError, match="policy"):
        canonical_url(raw)


@pytest.mark.parametrize(
    "addr",
    [
        "127.0.0.1",
        "10.0.0.1",
        "100.64.0.1",
        "169.254.169.254",
        "224.0.0.1",
        "192.0.2.1",
        "::",
        "::1",
        "fc00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "64:ff9b::808:808",
        "2002:0808:0808::1",
        "2001:db8::1",
        "ff02::1",
        "168.63.129.16",
        PUBLIC,
    ],
)
def test_mixed_dns_denied_before_connect(addr: str) -> None:
    denied = ("8.8.8.8/32",) if addr == PUBLIC else ()
    with (
        patch(
            "socket.getaddrinfo",
            return_value=[
                (socket.AF_INET, 1, 0, "", ("1.1.1.1", 443)),
                (
                    socket.AF_INET6 if ":" in addr else socket.AF_INET,
                    1,
                    0,
                    "",
                    (addr, 443),
                ),
            ],
        ),
        patch("socket.socket") as sock,
        pytest.raises(FetchError, match="policy"),
    ):
        exchange(HOP.model_copy(update={"denied_networks": denied}))
    sock.assert_not_called()


def test_mapped_public_address() -> None:
    assert public_address("::ffff:8.8.8.8", ()) == PUBLIC
    assert public_address("2606:4700:4700::1111", ()) == "2606:4700:4700::1111"


@pytest.mark.parametrize("peer", [(PUBLIC, 443), ("127.0.0.1", 443), (PUBLIC, 80)])
def test_pinning_tls_headers_and_peer_check(
    peer: tuple[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The second resolver result must never be consumed within this connection.
    answers = [[(socket.AF_INET, 1, 0, "", (ip, 443))] for ip in (PUBLIC, "127.0.0.1")]
    monkeypatch.setenv("HTTPS_PROXY", "https://ignored.example/")
    sock = Mock()
    sock.fileno.return_value = -1
    sock.getpeername.return_value = peer
    sock.recv.side_effect = [
        b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nok"
    ]
    sock.send.side_effect = len

    def tls(ctx: ssl.SSLContext, raw: object, server_hostname: str) -> Mock:
        assert ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED
        assert server_hostname == HOST and raw is sock
        return sock

    with (
        patch("socket.getaddrinfo", side_effect=answers) as dns,
        patch("socket.socket", return_value=sock),
        patch.object(
            ssl.SSLContext, "wrap_socket", autospec=True, side_effect=tls
        ) as wrap,
    ):
        if peer == (PUBLIC, 443):
            assert exchange(HOP).body == "ok"
            wire = b"".join(c.args[0] for c in sock.send.call_args_list).lower()
            assert (
                f"host: {HOST}".encode() in wire
                and b"authorization:" not in wire
                and b"cookie:" not in wire
            )
            wrap.assert_called_once()
        else:
            with pytest.raises(FetchError, match="policy"):
                exchange(HOP)
            wrap.assert_not_called()
            sock.send.assert_not_called()
            sock.close.assert_called()
    sock.connect.assert_called_once_with((PUBLIC, 443))
    dns.assert_called_once_with(HOST + ".", 443, type=socket.SOCK_STREAM)


class Chunks(httpx.SyncByteStream):
    def __init__(self, pieces: tuple[bytes, ...]) -> None:
        self.pieces = pieces

    def __iter__(self) -> Iterator[bytes]:
        yield from self.pieces


@pytest.mark.parametrize(
    ("headers", "chunks", "code"),
    [
        (
            {"content-type": "text/plain", "content-length": str(LIMIT + 1)},
            (),
            "size_limit",
        ),
        ({"content-type": "text/plain"}, (b"a" * LIMIT, b"x"), "size_limit"),
        (
            {"content-type": "text/plain", "content-length": "1"},
            (b"ab",),
            "invalid_response",
        ),
        ({"content-type": "application/pdf"}, (b"pdf",), "content_type"),
        ({"content-type": "text/html; charset=iso-8859-1"}, (), "content_type"),
        (
            {"content-type": "text/plain", "content-encoding": "gzip"},
            (gzip.compress(b"x" * (LIMIT + 1)),),
            "content_type",
        ),
    ],
)
def test_stream_limits(
    headers: dict[str, str], chunks: tuple[bytes, ...], code: str
) -> None:
    response = httpx.Response(200, headers=headers, stream=Chunks(chunks))
    with pytest.raises(FetchError, match=code):
        read_page(response, ("text/plain", "text/html"))


def test_html_extraction_has_no_secondary_requests() -> None:
    import hashlib

    html = b"<html><body><article><p>The synthetic record lists three observations for the research evaluation.</p><script>secret_script()</script><img src='https://ignored.example/x'></article></body></html>"
    with (
        patch("socket.getaddrinfo", side_effect=AssertionError),
        patch("socket.socket", side_effect=AssertionError),
    ):
        result = read_page(
            httpx.Response(
                200, headers={"content-type": "text/html"}, stream=Chunks((html,))
            ),
            ("text/html",),
        )
    assert "three observations" in result.body and "secret_script" not in result.body
    assert result.source_hash == hashlib.sha256(html).hexdigest()


def test_wall_deadline_kills_and_reaps_a_stalled_worker() -> None:
    # Substitute only the child program. Exercise real OS timeout and cleanup.
    popen = subprocess.Popen
    children: list[subprocess.Popen[bytes]] = []

    def stalled(args: list[str], **kwargs: object) -> subprocess.Popen[bytes]:
        assert args == [sys.executable, "-I", "-m", fetch.__name__]
        assert kwargs["env"] == {} and kwargs["stderr"] == subprocess.DEVNULL
        child = popen(
            [sys.executable, "-I", "-c", "import time; time.sleep(30)"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
        )
        children.append(child)
        return child

    before = time.monotonic()
    with (
        patch("subprocess.Popen", side_effect=stalled),
        pytest.raises(FetchError, match="timeout"),
    ):
        live_hop(HOP, 0.1)
    assert len(children) == 1 and children[0].poll() is not None
    assert time.monotonic() - before < 5


@pytest.mark.parametrize("kind", [httpx.ReadTimeout, httpx.ConnectError])
def test_worker_strips_transport_diagnostics(
    kind: type[httpx.HTTPError],
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "synthetic-" + "private-marker"

    def fail(hop: Hop) -> Page:
        logging.getLogger("httpcore.http11").debug("fixture header %s", secret)
        raise kind(secret)

    caplog.set_level(logging.DEBUG)
    old = logging.root.manager.disable
    try:
        with (
            patch.object(fetch, "exchange", side_effect=fail),
            patch.object(
                sys,
                "stdin",
                io.TextIOWrapper(io.BytesIO(HOP.model_dump_json().encode())),
            ),
        ):
            fetch._worker()
    finally:
        logging.disable(old)
    output = capsys.readouterr()
    assert secret not in output.out + output.err + caplog.text
    assert Page.model_validate_json(output.out).error == (
        "timeout" if kind == httpx.ReadTimeout else "unavailable"
    )


@pytest.mark.parametrize("status", [429, 403, 503])
def test_http_failures(status: int) -> None:
    response = httpx.Response(status, headers={"Retry-After": "20"})
    if status == 503:
        with pytest.raises(FetchError, match="unavailable") as exc:
            read_page(response, HOP.types)
        assert exc.value.status == 503
    else:
        assert read_page(response, HOP.types).retry_after == 20


def test_redirect_rebinding_denied_before_second_socket() -> None:
    from long_horizon_agent_harness.research import Fetch, Research
    from long_horizon_agent_harness.safety import Credentials

    clock = 0.0

    def hop(request: Hop, seconds: float) -> Page:
        nonlocal clock
        clock += 2
        return exchange(request)

    sock = Mock()
    sock.fileno.return_value = -1
    sock.getpeername.return_value = (PUBLIC, 443)
    sock.send.side_effect = len
    sock.recv.return_value = b"HTTP/1.1 302 Found\r\nLocation: next\r\nSet-Cookie: secret=redacted\r\nContent-Length: 0\r\n\r\n"
    answers = [[(socket.AF_INET, 1, 0, "", (ip, 443))] for ip in (PUBLIC, "127.0.0.1")]
    with (
        patch("socket.getaddrinfo", side_effect=answers) as dns,
        patch("socket.socket", return_value=sock) as dial,
        patch.object(ssl.SSLContext, "wrap_socket", return_value=sock),
        patch("long_horizon_agent_harness.research.live_hop", side_effect=hop),
        patch.object(time, "monotonic", side_effect=lambda: clock),
        pytest.raises(FetchError, match="policy"),
    ):
        Research(Credentials(), (f"https://{HOST}/articles/",)).run(
            "fetch_url", Fetch(url=HOP.url), "0" * 64, 10
        )
    assert dns.call_count == 2
    dial.assert_called_once()
    sock.connect.assert_called_once_with((PUBLIC, 443))


def test_declared_identity_large_text_is_marked_as_excerpt() -> None:
    raw = b"a" * 32769
    page = read_page(
        httpx.Response(
            200, headers={"content-type": "text/plain"}, stream=Chunks((raw,))
        ),
        ("text/plain",),
    )
    assert len(page.body) == 32768 and page.truncated
