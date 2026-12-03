"""Immutable public shell assets loaded only from an operator-selected static build."""

import base64
import hashlib
import re
from pathlib import Path

from starlette.responses import Response

TYPES = {
    ".css": "text/css",
    ".js": "application/javascript",
    ".woff2": "font/woff2",
}


class Bundle:
    def __init__(self, directory: Path) -> None:
        index = (directory / "index.html").read_bytes()
        inline = re.findall(rb"<script(?:\\s[^>]*)?>(.*?)</script>", index, re.S | re.I)
        hashes = " ".join(
            "'sha256-" + base64.b64encode(hashlib.sha256(body).digest()).decode() + "'"
            for body in inline
            if body
        )
        self.policy = (
            f"default-src 'none'; script-src 'self' {hashes}; style-src 'self' 'unsafe-inline'; "
            "font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
            "object-src 'none'; form-action 'none'; base-uri 'none'"
        )
        self.assets = {"/": (index, "text/html")}
        for path in (directory / "_next/static").rglob("*"):
            if path.is_file() and path.suffix in TYPES:
                if not path.resolve().is_relative_to(directory.resolve()):
                    raise ValueError("Asset outside reviewed build")
                self.assets["/" + path.relative_to(directory).as_posix()] = (
                    path.read_bytes(),
                    TYPES[path.suffix],
                )

    def response(self, path: str) -> Response:
        data, media = self.assets[path]
        return Response(
            data,
            media_type=media,
            headers={
                "Content-Security-Policy": self.policy,
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            },
        )
