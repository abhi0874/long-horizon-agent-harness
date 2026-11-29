"""Four synthetic tasks, with independent response fixtures and scoring rules."""

from pathlib import Path

from pydantic import JsonValue

from ..config import RunConfig
from ..providers import ProviderResponse, ToolCall, Usage
from ..state import canonical
from .spec import (
    CodeCase,
    CodeRules,
    DocumentRules,
    Fixture,
    PublicTask,
    ResearchRules,
    SiteRules,
    TaskSpec,
)

BUDGET = RunConfig(
    max_steps=16, max_tokens=24000, max_output_tokens=512, time_limit_s=90, timeout_s=20
)
URL = "https://en.wikipedia.org/wiki/Synthetic_research_ledger"
CORPUS_HASH = "cc70193b22368114b28aa4ac2b261c238681f9b30c4c619500b4abfb785efa89"


def action(name: str, arguments: dict[str, JsonValue]) -> ProviderResponse:
    return ProviderResponse(
        model=BUDGET.model,
        finish_reason="tool_calls",
        tool_calls=(ToolCall(name=name, arguments=arguments),),
        usage=Usage(source="fixture", input_tokens=32, output_tokens=32),
    )


def write(path: str, text: str) -> ProviderResponse:
    return action("write_file", {"path": path, "text": text, "expected": None})


def fixture(*responses: ProviderResponse, corpus: Path | None = None) -> Fixture:
    return Fixture(
        version="mock-v1",
        responses=(
            *responses,
            ProviderResponse(
                model=BUDGET.model,
                finish_reason="stop",
                content='{"action":"complete"}',
                usage=Usage(source="fixture", input_tokens=32, output_tokens=4),
            ),
        ),
        corpus=corpus,
        corpus_hash=CORPUS_HASH if corpus else None,
    )


def initial_tasks(corpus: Path) -> tuple[TaskSpec, ...]:
    report = f"""# Ledger snapshot

## Summary
The synthetic ledger supplies a count.

## Findings
> "The research ledger records three observations." [{URL}]

## Sources
{URL}
"""
    code = """def totals(values):
    return {"count": len(values), "sum": sum(values)}
"""
    document = canonical(
        {
            "title": "Workshop handoff",
            "sections": [
                {
                    "heading": "Overview",
                    "fields": {"owner": "Facilities", "room": "Maple"},
                },
                {"heading": "Schedule", "fields": {"seats": 12, "confirmed": True}},
            ],
        }
    )
    home = """<!doctype html><html lang="en"><head><title>Workshop</title>
<link rel="stylesheet" href="assets/site.css"></head><body>
<h1>Workshop</h1><a href="schedule.html#times">Schedule</a></body></html>"""
    schedule = """<!doctype html><html lang="en"><head><title>Schedule</title>
<link rel="stylesheet" href="assets/site.css"></head><body>
<h1 id="times">Schedule</h1><a href="index.html">Home</a></body></html>"""
    return (
        TaskSpec(
            public=PublicTask(
                id="ledger-report",
                category="research",
                budget=BUDGET,
                prompt=f"Fetch {URL} and submit report.md with Summary, Findings and Sources in order. In Findings use a Markdown blockquote with a verbatim passage about the observation count in double quotes followed by the source URL in square brackets. List the fetched URL in Sources.",
                artifacts=("report.md",),
                tools=("fetch_url", "write_file"),
                fetch_scope=(URL,),
            ),
            fixture=fixture(
                action("fetch_url", {"url": URL}),
                write("report.md", report),
                corpus=corpus,
            ),
            rules=ResearchRules(
                sections=("Summary", "Findings", "Sources"),
                url=URL,
                required_quote="The research ledger records three observations.",
            ),
        ),
        TaskSpec(
            public=PublicTask(
                id="ledger-code",
                category="coding",
                budget=BUDGET,
                prompt="Write ledger.py with totals(values), accepting a list of integers and returning a dictionary with integer count and sum fields. Include a README.md describing the API.",
                artifacts=("ledger.py", "README.md"),
            ),
            fixture=fixture(
                write("ledger.py", code),
                write("README.md", "Call totals(values) to get the count and sum.\n"),
            ),
            rules=CodeRules(
                cases=(
                    CodeCase(arguments=([],), expected={"count": 0, "sum": 0}),
                    CodeCase(arguments=([7, -2, 7],), expected={"count": 3, "sum": 12}),
                    CodeCase(arguments=([-9, -4],), expected={"count": 2, "sum": -13}),
                    CodeCase(arguments=([0],), expected={"count": 1, "sum": 0}),
                )
            ),
        ),
        TaskSpec(
            public=PublicTask(
                id="workshop-document",
                category="document",
                budget=BUDGET,
                prompt="Write handoff.json with title Workshop handoff and a sections array. Each section has a heading and fields object. Overview records owner Facilities and room Maple. Schedule records 12 seats and confirmed true, retaining their JSON types. Place Overview before Schedule.",
                artifacts=("handoff.json",),
            ),
            fixture=fixture(write("handoff.json", document)),
            rules=DocumentRules(
                title="Workshop handoff",
                sections=("Overview", "Schedule"),
                required_fields={
                    "Overview.owner": "Facilities",
                    "Overview.room": "Maple",
                    "Schedule.seats": 12,
                    "Schedule.confirmed": True,
                },
            ),
        ),
        TaskSpec(
            public=PublicTask(
                id="workshop-site",
                category="website",
                budget=BUDGET,
                prompt="Produce valid static index.html and schedule.html titled Workshop and Schedule respectively. Each page needs an h1, a local link to the other page and a link to assets/site.css. Set the body text color with one CSS rule using a six-digit hex color or a named color such as navy. Keep this site entirely local and static.",
                artifacts=("index.html", "schedule.html", "assets/site.css"),
            ),
            fixture=fixture(
                write("index.html", home),
                write("schedule.html", schedule),
                write("assets/site.css", "body { color: navy; }\n"),
            ),
            rules=SiteRules(
                pages={"index.html": "Workshop", "schedule.html": "Schedule"},
                stylesheet="assets/site.css",
            ),
        ),
    )
