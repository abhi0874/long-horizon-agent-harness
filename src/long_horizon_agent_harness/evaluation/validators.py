"""Check committed outputs using evaluator-owned evidence and sandbox programs."""

import hashlib
import json
import posixpath
import re
import uuid
from html.parser import HTMLParser
from urllib.parse import urlsplit

from ..ollama import unique_json
from ..sandbox import Sandbox
from ..state import canonical, digest
from .spec import CodeRules, DocumentRules, ResearchRules, SiteRules

Receipts = tuple[tuple[str, str, object], ...]


def check_report(
    text: str, rules: ResearchRules, receipts: Receipts, source: str | dict[str, str]
) -> tuple[str, ...]:
    sections: dict[str, list[str]] = {}
    current = ""
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            if current in sections:
                return ("duplicate report section",)
            sections[current] = []
        elif current and line.strip():
            sections[current].append(line.strip())
    if tuple(sections) != rules.sections or not all(sections.values()):
        return ("missing, empty or misordered report sections",)
    findings = sections["Findings"]
    sources = sections["Sources"]
    mentioned_urls = re.findall(r"https?://[^\s<>\]\)]+", text)
    required = {rules.url: rules.required_quote, **rules.additional_quotes}
    bodies = {rules.url: source} if isinstance(source, str) else source
    if sources != list(required) or any(url not in required for url in mentioned_urls):
        return ("missing or fabricated source listing",)
    verified = {
        url
        for url in required
        if url in bodies
        for name, attempt, evidence in receipts
        if name == "fetch_url"
        and isinstance(evidence, dict)
        and evidence.get("url") == url
        and evidence.get("fetch_log_ref") == attempt
        and evidence.get("source_hash")
        == hashlib.sha256(bodies[url].encode()).hexdigest()
        and evidence.get("text") == bodies[url]
        and evidence.get("classification") == "untrusted"
    }
    if verified != required.keys():
        return ("source has no matching committed fetch receipt",)
    quotes = set()
    for line in findings:
        match = re.fullmatch(r'> "([^"]+)" \[(https://[^\s\]]+)\]', line)
        if not match or match[2] not in verified or match[1] not in bodies[match[2]]:
            return ("unsupported quotation or citation",)
        quotes.add((match[2], match[1]))
    if not required.items() <= quotes:
        return ("required source passage missing",)
    if any(
        not re.fullmatch(pattern, " ".join(sections["Summary"]).removesuffix("."), re.I)
        for pattern in rules.summary_patterns
    ):
        return ("required summary evidence missing",)
    return ()


def check_document(text: str, rules: DocumentRules) -> tuple[str, ...]:
    doc = unique_json(text)
    if (
        not isinstance(doc, dict)
        or set(doc) != {"title", "sections"}
        or doc["title"] != rules.title
    ):
        return ("invalid document title or schema",)
    sections = doc["sections"]
    if not isinstance(sections, list) or any(
        not isinstance(s, dict)
        or set(s) != {"heading", "fields"}
        or not isinstance(s["fields"], dict)
        or not s["fields"]
        for s in sections
    ):
        return ("invalid or empty document sections",)
    if tuple(s["heading"] for s in sections) != rules.sections:
        return ("missing or misordered document sections",)
    fields = {
        f"{s['heading']}.{key}": value
        for s in sections
        for key, value in s["fields"].items()
    }
    if set(fields) != rules.required_fields.keys() or any(
        canonical(fields[key]) != canonical(value)
        for key, value in rules.required_fields.items()
    ):
        return ("document required fields or values differ",)
    return ()


def sandbox_check(sandbox: Sandbox, files: dict[str, bytes], program: str) -> str:
    run = uuid.uuid4().hex
    result = sandbox.execute(
        run, digest([run, "validation"]), files, program, "python", 15
    )
    if result.status != "ok" or result.exit_code != 0 or result.truncated:
        raise ValueError("sandbox check failed")
    return result.stdout


def check_code(
    files: dict[str, bytes], rules: CodeRules, sandbox: Sandbox
) -> tuple[str, ...]:
    # Only the test inputs and invocation enter the container. The oracle stays on the host.
    program = f"""import json
import py_compile
import sys
py_compile.compile("/input/{rules.module}.py", cfile="/work/submission.pyc", doraise=True)
sys.path.insert(0, '/input')
from {rules.module} import {rules.function} as evaluate
for args in json.loads({json.dumps([case.arguments for case in rules.cases])!r}):
    print(json.dumps(evaluate(*args), allow_nan=False), flush=True)
"""
    try:
        lines = sandbox_check(
            sandbox, {rules.module + ".py": files[rules.module + ".py"]}, program
        ).splitlines()
        if len(lines) != len(rules.cases):
            return ("functional test result count differs",)
        return tuple(
            f"hidden functional case {i} failed"
            for i, (line, case) in enumerate(zip(lines, rules.cases, strict=True), 1)
            if canonical(unique_json(line)) != canonical(case.expected)
        )
    except (OSError, ValueError, RecursionError):
        return ("hidden functional execution failed",)


class Page(HTMLParser):
    void = frozenset(
        {
            "meta",
            "link",
            "img",
            "br",
            "hr",
            "input",
            "source",
            "area",
            "base",
            "embed",
            "param",
            "col",
            "track",
            "wbr",
        }
    )

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.seen: set[str] = set()
        self.ids: set[str] = set()
        self.refs: list[tuple[str, str]] = []
        self.title = ""
        self.body: list[str] = []
        self.heading: list[str] = []
        self.doctype = False

    def handle_decl(self, decl: str) -> None:
        if decl.lower() != "doctype html" or self.seen or self.doctype:
            raise ValueError("invalid doctype")
        self.doctype = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = dict(attrs)
        required_parent = {"head": "html", "body": "html", "title": "head"}
        if (
            tag
            in {
                "base",
                "script",
                "style",
                "iframe",
                "object",
                "embed",
                "form",
                "svg",
                "math",
            }
            or any(
                key.startswith("on")
                or key in {"srcset", "style", "srcdoc", "http-equiv"}
                for key in data
            )
            or (tag == "html" and self.stack)
            or (not self.stack and tag != "html")
            or (
                tag in required_parent
                and (not self.stack or self.stack[-1] != required_parent[tag])
            )
            or (tag in {"html", "head", "body", "title"} and tag in self.seen)
            or len(data) != len(attrs)
        ):
            raise ValueError("invalid or unsupported HTML")
        self.seen.add(tag)
        if tag not in self.void:
            self.stack.append(tag)
        ident = data.get("id")
        if ident:
            if ident in self.ids:
                raise ValueError("duplicate HTML id")
            self.ids.add(ident)
        for attr in ("href", "src"):
            if attr in data:
                kind: str = attr
                if (
                    tag == "link"
                    and data.get("rel") == "stylesheet"
                    and "head" in self.stack
                ):
                    kind = "stylesheet"
                elif tag == "a" and attr == "href" and "body" in self.stack:
                    kind = "navigation"
                self.refs.append((kind, data[attr] or ""))

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack.pop() != tag:
            raise ValueError("unbalanced HTML")

    def handle_data(self, data: str) -> None:
        if "body" in self.stack:
            self.body.append(data)
            if "h1" in self.stack:
                self.heading.append(data)
        if self.stack and self.stack[-1] == "title":
            self.title += data


def check_site(
    files: dict[str, bytes], rules: SiteRules, sandbox: Sandbox
) -> tuple[str, ...]:
    pages: dict[str, Page] = {}
    try:
        for path, title in rules.pages.items():
            page = Page()
            page.feed(files[path].decode())
            page.close()
            if (
                page.stack
                or not page.doctype
                or page.title.strip() != title
                or not "".join(page.heading).strip()
                or not {"html", "head", "body", "h1"} <= page.seen
            ):
                return (f"invalid HTML structure or title in {path}",)
            if path in rules.body_text and rules.body_text[path] not in " ".join(
                " ".join(page.body).split()
            ):
                return (f"required page content missing in {path}",)
            if (
                path in rules.fragments
                and ("navigation", rules.fragments[path]) not in page.refs
            ):
                return (f"required fragment link missing in {path}",)
            pages[path] = page
        css = files[rules.stylesheet].decode()
        colors = r"#[0-9a-f]{6}|black|white|gray|red|green|blue|navy|purple|teal|yellow"
        if not re.fullmatch(
            rf"\s*body\s*\{{\s*color\s*:\s*(?:{colors})\s*;\s*\}}\s*", css, re.I
        ):
            return ("stylesheet lacks a valid body color rule",)
        for path, page in pages.items():
            styles = set()
            links = set()
            for kind, ref in page.refs:
                url = urlsplit(ref)
                if (
                    not ref
                    or url.scheme
                    or url.netloc
                    or url.query
                    or ref.startswith("/")
                    or any(c in ref for c in "\\%")
                    or any(ord(c) <= 32 for c in ref)
                ):
                    return (f"unsupported URL in {path}",)
                target = (
                    posixpath.normpath(
                        posixpath.join(posixpath.dirname(path), url.path)
                    )
                    if url.path
                    else path
                )
                if target not in files or (
                    url.fragment
                    and (target not in pages or url.fragment not in pages[target].ids)
                ):
                    return (f"broken internal link or asset in {path}",)
                if kind == "stylesheet":
                    styles.add(target)
                if kind == "navigation":
                    links.add(target)
            if rules.stylesheet not in styles or not (pages.keys() - {path}) <= links:
                return (f"required navigation or stylesheet missing in {path}",)
        # A static build stages the validated pages and assets into a clean site root.
        program = f"""from pathlib import Path
import hashlib
import json
import shutil
root = Path('/work/site')
for path in json.loads({json.dumps(sorted(files))!r}):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path('/input') / path, target)
print(json.dumps({{str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in sorted(root.rglob('*')) if p.is_file()}}))
"""
        if unique_json(sandbox_check(sandbox, files, program)) != {
            path: hashlib.sha256(data).hexdigest() for path, data in files.items()
        }:
            return ("static build receipt differs from committed outputs",)
    except (OSError, ValueError, RecursionError):
        return ("invalid site HTML, asset or build",)
    return ()
