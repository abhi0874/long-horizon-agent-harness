from pathlib import Path

from fastapi.testclient import TestClient

from long_horizon_agent_harness.web.api import create_app


def test_shell_authority_and_private_routes(tmp_path: Path) -> None:
    root = tmp_path / "export"
    static = root / "_next/static"
    static.mkdir(parents=True)
    (root / "index.html").write_text("<script>void 0</script>")
    (static / "chunk.js").write_text("void 0")
    (static / "private.db").write_bytes(b"private")
    app = create_app(tmp_path / "catalog", 8765, ui=root)
    with TestClient(
        app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 1234)
    ) as client:
        direct = {"sec-fetch-site": "none"}
        local = {"sec-fetch-site": "same-origin"}
        index = client.get("/", headers=direct)
        assert (
            index.status_code == 200
            and "'sha256-" in index.headers["content-security-policy"]
        )
        for headers in (
            direct | {"host": "example.invalid"},
            direct | {"origin": "null"},
            {"sec-fetch-site": "cross-site"},
        ):
            assert client.get("/", headers=headers).status_code == 403
        assert client.get("/_next/static/chunk.js", headers=local).status_code == 200
        assert client.get("/_next/static/private.db", headers=local).status_code == 401
        assert client.get("/api/v1/overview", headers=local).status_code == 401
        assert client.get("/api/v1/overview", headers=direct).status_code == 403
        assert client.post("/", headers=local).status_code == 403
