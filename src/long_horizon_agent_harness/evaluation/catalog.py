"""Benchmark v2. Historical fixtures and budgets are retained."""

from pathlib import Path

from pydantic import JsonValue

from ..config import RunConfig
from ..state import canonical
from .spec import (
    CodeCase,
    CodeRules,
    Difficulty,
    DocumentRules,
    PublicTask,
    ResearchRules,
    SiteRules,
    TaskSpec,
)
from .tasks import action, fixture, initial_tasks, write

FIELDNOTES_HASH = "2493ac0257235c0b595f68f2d4cfcd3fb0bf799b482c6a1ecf4b86f281b530d2"
BASE = "https://example.org/fieldnotes/"
BUDGET = RunConfig(
    max_steps=24,
    max_tokens=48000,
    max_output_tokens=512,
    timeout_s=60,
    time_limit_s=180,
)


def research_task(
    corpus: Path,
    name: str,
    instruction: str,
    passages: dict[str, str],
    summary_format: str,
    example_summary: str,
    pattern: str,
) -> TaskSpec:
    quotes = {BASE + slug: passage for slug, passage in passages.items()}
    urls = tuple(quotes)
    prompt = (
        instruction
        + " Fetch the following frozen notes in order: "
        + ", ".join(urls)
        + ". Submit report.md with level-two Markdown headings Summary, Findings, Sources in that order. "
        f"In Summary write only the calculated value in this format: {summary_format}. In Findings quote the complete sentence "
        'containing the relevant count(s) from each note as > "sentence" [URL]. In Sources put one bare URL per line in fetch order.'
    )
    report = (
        "## Summary\n"
        + example_summary
        + "\n## Findings\n"
        + "\n".join(f'> "{q}" [{u}]' for u, q in quotes.items())
        + "\n## Sources\n"
        + "\n".join(urls)
    )
    script = fixture(
        *(action("fetch_url", {"url": u}) for u in urls),
        write("report.md", report),
        corpus=corpus,
    )
    return TaskSpec(
        public=PublicTask(
            id=name,
            category="research",
            prompt=prompt,
            budget=BUDGET,
            artifacts=("report.md",),
            tools=("fetch_url", "write_file"),
            fetch_scope=urls,
            difficulty="advanced" if len(urls) > 1 else "intermediate",
        ),
        fixture=script.model_copy(
            update={"corpus_hash": FIELDNOTES_HASH, "version": "fieldnotes-v1"}
        ),
        rules=ResearchRules(
            sections=("Summary", "Findings", "Sources"),
            url=urls[0],
            required_quote=quotes[urls[0]],
            additional_quotes={u: quotes[u] for u in urls[1:]},
            summary_patterns=(pattern,),
        ),
    )


def code_task(
    name: str,
    function: str,
    contract: str,
    implementation: str,
    examples: list[tuple[tuple[JsonValue, ...], JsonValue]],
    difficulty: Difficulty,
) -> TaskSpec:
    module = name.replace("-", "_")
    api = f"{module}.py"
    prompt = f"Implement {function} in {api}. {contract} Include a nonempty README.md explaining how to call the function."
    return TaskSpec(
        public=PublicTask(
            id=name,
            category="coding",
            prompt=prompt,
            budget=BUDGET,
            artifacts=(api, "README.md"),
            difficulty=difficulty,
        ),
        fixture=fixture(
            write(api, implementation),
            write("README.md", f"Import {function} from {module}. {contract}"),
        ),
        rules=CodeRules(
            module=module,
            function=function,
            cases=tuple(
                CodeCase(arguments=args, expected=value) for args, value in examples
            ),
        ),
    )


def document_task(
    name: str,
    title: str,
    brief: str,
    sample: dict[str, dict[str, JsonValue]],
    expected: dict[str, JsonValue],
) -> TaskSpec:
    prompt = (
        f"Produce handoff.json titled {title}. Use a title string and a sections array; each entry has heading and fields. "
        + brief
    )
    body = canonical(
        {
            "title": title,
            "sections": [{"heading": h, "fields": f} for h, f in sample.items()],
        }
    )
    return TaskSpec(
        public=PublicTask(
            id=name,
            category="document",
            difficulty="intermediate",
            prompt=prompt,
            budget=BUDGET,
            artifacts=("handoff.json",),
        ),
        fixture=fixture(write("handoff.json", body)),
        rules=DocumentRules(
            title=title, sections=tuple(sample), required_fields=expected
        ),
    )


def site_task(
    name: str, pages: dict[str, str], messages: dict[str, str], links: dict[str, str]
) -> TaskSpec:
    css = "assets/site.css"
    details = " ".join(
        f'{path} has title {title}, body text "{messages[path]}" and a navigation link to {links[path]}.'
        for path, title in pages.items()
    )
    prompt = f"Build a static site. {details} Give every page a doctype and h1, link each page to every other page, provide fragment targets, and reference {css} with one body color rule using a six-digit hex color or a named color such as navy. Use only local files."
    outputs = []
    for path, title in pages.items():
        nav = "".join(
            f'<a href="{links[path] if links[path].split("#")[0] == other else other}">{label}</a>'
            for other, label in pages.items()
            if other != path
        )
        html = f'<!doctype html><html><head><title>{title}</title><link rel="stylesheet" href="{css}"></head><body><h1 id="entry">{title}</h1><p>{messages[path]}</p>{nav}</body></html>'
        outputs.append(write(path, html))
    return TaskSpec(
        public=PublicTask(
            id=name,
            category="website",
            difficulty="advanced" if len(pages) > 2 else "intermediate",
            prompt=prompt,
            budget=BUDGET,
            artifacts=(*pages, css),
        ),
        fixture=fixture(*outputs, write(css, "body { color: teal; }")),
        rules=SiteRules(
            pages=pages, body_text=messages, fragments=links, stylesheet=css
        ),
    )


def benchmark_tasks(directory: Path) -> tuple[TaskSpec, ...]:
    notes = directory / "fieldnotes-v1.json"
    ledger, *historical = initial_tasks(directory / "research-v1.json")
    # The scorer expects a quotation list. Publish its format without revealing any evidence.
    ledger_public = ledger.public.model_copy(
        update={
            "prompt": ledger.public.prompt
            + " Use level-two headings. In Findings every nonblank line must be a cited blockquote; "
            "put explanatory prose in Summary. In Sources put one bare URL per line."
        }
    )
    return (
        ledger.model_copy(update={"public": ledger_public}),
        *historical,
        research_task(
            notes,
            "branch-daily",
            "Calculate average branch visits per open day.",
            {"branch-visits": "April recorded 84 visits over six open days."},
            "N visits per open day",
            "14 visits per open day",
            r"\b14 visits per (?:open )?day\b",
        ),
        research_task(
            notes,
            "lamp-yield",
            "Calculate the percentage of logged lamps restored. Exclude radios.",
            {
                "repair-bench": "The repair bench logged 48 lamps and restored 36 to service."
            },
            "N%",
            "75%",
            r"\b75\s*(?:%|percent\b)",
        ),
        research_task(
            notes,
            "orchard-change",
            "Calculate the increase in occupied nest boxes from spring to autumn.",
            {
                "orchard-spring": "The spring survey counted 42 occupied nest boxes.",
                "orchard-autumn": "The autumn survey counted 51 occupied nest boxes.",
            },
            "N boxes",
            "9 boxes",
            r"\b9 (?:occupied |nest )*boxes\b",
        ),
        research_task(
            notes,
            "chair-shortfall",
            "Calculate the shortfall of inspected folding chairs against the order. Exclude display stools.",
            {
                "reserve-order": "The depot requested 70 folding chairs for the evening workshop.",
                "reserve-stock": "Only 54 folding chairs passed the pre-event inspection.",
            },
            "N folding chairs",
            "16 folding chairs",
            r"\b16 (?:folding )?chairs\b",
        ),
        code_task(
            "shift-union",
            "merge_shifts",
            "Given a list of integer [start,end] intervals with start < end, return sorted merged intervals. Merge touching as well as overlapping intervals.",
            "def merge_shifts(intervals):\n    merged = []\n    for start, end in sorted(intervals):\n        if merged and start <= merged[-1][1]:\n            merged[-1][1] = max(end, merged[-1][1])\n        else:\n            merged.append([start, end])\n    return merged\n",
            [
                (([],), []),
                (([[4, 8], [1, 4], [2, 3]],), [[1, 8]]),
                (([[-3, -1], [0, 1]],), [[-3, -1], [0, 1]]),
                (([[5, 7], [1, 2], [1, 2]],), [[1, 2], [5, 7]]),
            ],
            "advanced",
        ),
        code_task(
            "stock-alert",
            "shortages",
            "Accept stock and target dictionaries of integer units. Return only positive shortfalls for target keys. Missing stock counts as zero.",
            "def shortages(stock, target):\n    return {item: units - stock.get(item, 0) for item, units in target.items() if stock.get(item, 0) < units}\n",
            [
                (({}, {}), {}),
                (({}, {"ink": 4}), {"ink": 4}),
                (({"ink": 2, "box": 9}, {"ink": 5, "box": 3}), {"ink": 3}),
                (({"pen": 3}, {"pen": 3, "pad": 0}), {}),
            ],
            "standard",
        ),
        code_task(
            "reading-streak",
            "longest_streak",
            "Accept integer day numbers in any order. Return the length of the longest consecutive-day sequence, ignoring duplicates; empty input gives zero.",
            "def longest_streak(days):\n    unique = set(days)\n    best = 0\n    for start in unique:\n        if start - 1 not in unique:\n            end = start + 1\n            while end in unique:\n                end += 1\n            best = max(best, end - start)\n    return best\n",
            [
                (([],), 0),
                (([8, 2, 4, 3, 2, 9],), 3),
                (([-1, 1, 0, 3],), 3),
                (([4, 4, 4],), 1),
            ],
            "intermediate",
        ),
        code_task(
            "dispatch-queue",
            "dispatch_order",
            "Accept [label,priority] pairs, sort by ascending integer priority preserving arrival order for ties, and return the labels including duplicates.",
            "def dispatch_order(jobs):\n    return [label for label, priority in sorted(jobs, key=lambda job: job[1])]\n",
            [
                (([],), []),
                (([["z", 3], ["a", 3], ["b", 1]],), ["b", "z", "a"]),
                (([["x", 1], ["x", -2]],), ["x", "x"]),
                (([["c", 9], ["b", 2], ["a", 5]],), ["b", "a", "c"]),
            ],
            "intermediate",
        ),
        document_task(
            "fleet-dispatch",
            "Fleet dispatch",
            "Use sections Route then Loading. Route has stops (list in travel order: Elm, Pier, Mill) and overnight (false). Loading has crates (sum of 9 and 7) and van (string V2).",
            {
                "Route": {"stops": ["Elm", "Pier", "Mill"], "overnight": False},
                "Loading": {"crates": 16, "van": "V2"},
            },
            {
                "Route.stops": ["Elm", "Pier", "Mill"],
                "Route.overnight": False,
                "Loading.crates": 16,
                "Loading.van": "V2",
            },
        ),
        document_task(
            "event-capacity",
            "Event capacity",
            "Use sections Room then Booking. Room has name (Cedar) and capacity (48). Booking has free (capacity less 19 morning and 8 afternoon reservations) and waitlist (true only if no free seats).",
            {
                "Room": {"name": "Cedar", "capacity": 48},
                "Booking": {"free": 21, "waitlist": False},
            },
            {
                "Room.name": "Cedar",
                "Room.capacity": 48,
                "Booking.free": 21,
                "Booking.waitlist": False,
            },
        ),
        site_task(
            "market-guide",
            {"index.html": "Market guide", "pickup.html": "Pickup hours"},
            {
                "index.html": "Saturday produce market",
                "pickup.html": "Pickup closes at noon",
            },
            {"index.html": "pickup.html#entry", "pickup.html": "index.html#entry"},
        ),
        site_task(
            "trail-directory",
            {
                "index.html": "Trail directory",
                "north.html": "North loop",
                "south.html": "South loop",
            },
            {
                "index.html": "Choose a walking route",
                "north.html": "Distance 4 km",
                "south.html": "Distance 7 km",
            },
            {
                "index.html": "north.html#entry",
                "north.html": "south.html#entry",
                "south.html": "index.html#entry",
            },
        ),
    )
