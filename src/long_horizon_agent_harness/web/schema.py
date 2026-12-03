"""Document middleware requirements alongside FastAPI's generated DTOs and routes."""

import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI


def describe(app: FastAPI) -> None:
    schema = app.openapi()
    schema["components"]["securitySchemes"] = {
        "OperatorBearer": {"type": "http", "scheme": "bearer"},
        "LauncherCookie": {
            "type": "apiKey",
            "in": "cookie",
            "name": "horizon_LAUNCH_ID",
            "description": "Actual cookie name is unique per launch and supplied by Set-Cookie.",
        },
        "CsrfProof": {"type": "apiKey", "in": "header", "name": "X-Horizon-CSRF"},
    }
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            write = method != "get"
            exchange = path.endswith("/session") and method == "post"
            auth: dict[str, list[str]] = {"OperatorBearer": [], "LauncherCookie": []}
            if write:
                auth["CsrfProof"] = []
            operation["security"] = [] if exchange else [auth]
            params = operation.setdefault("parameters", [])
            params.append(
                {
                    "in": "header",
                    "name": "Sec-Fetch-Site",
                    "required": True,
                    "schema": {"const": "same-origin", "type": "string"},
                }
            )
            if write:
                params.append(
                    {
                        "in": "header",
                        "name": "Origin",
                        "required": True,
                        "description": "Exact launcher origin. Send application/json on all writes.",
                        "schema": {"type": "string"},
                    }
                )
            if path.endswith("/stream"):
                params.append(
                    {
                        "in": "header",
                        "name": "Last-Event-ID",
                        "required": False,
                        "description": "Overrides after on reconnection.",
                        "schema": {"type": "string"},
                    }
                )


def main() -> None:
    from .api import create_app

    with TemporaryDirectory() as root:
        app = create_app(Path(root), 8765)
        with closing(app.state.catalog):
            print(json.dumps(app.openapi(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
