"""Puts the numbers of results.json and quality.json where they are shown: README.md, docs/benchmark.md
and the chart docs/speed.svg. With --check nothing is written, and it fails if any of them is out of date.
"""

import decimal
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SPEED = json.loads((HERE / "results.json").read_text())
QUALITY = json.loads((HERE / "quality.json").read_text())
ENGINES = ["pdfblood", "PyMuPDF4LLM", "opendataloader", "pdfplumber", "PyMuPDF", "pdftotext", "MarkItDown"]
# the npm page of the package shows the README too, and there a picture needs its whole address
PICTURES = "https://raw.githubusercontent.com/ohernandezdev/pdfblood/main/docs"
TASKS = {"text": "Plain text", "tables": "Tables", "markdown": "Markdown with tables"}
EDIT = {"merge": "Merge into one", "split": "Split into pages", "rotate": "Turn all pages"}
# stands where a number of the quality test is still to come: null in quality.json
WAITS = "??"


def rows(task: str) -> list[dict]:
    """The results of one task, fastest first; tools that failed on a file come last, whatever their time."""
    return sorted((r for r in SPEED["results"] if r["task"] == task), key=lambda r: (bool(r["failed"]), r["seconds"]))


def one(engine: str, task: str) -> dict:
    return next(r for r in SPEED["results"] if (r["engine"], r["task"]) == (engine, task))


def number(value: float) -> str:
    return f"{value:.0f}" if value >= 10 else f"{value:.1f}"


def short(value: float) -> str:
    """Seconds, in milliseconds when it takes less than one."""
    return (seconds(value) if value >= 1 else f"{value * 1000:.0f} ms").replace(" ", "\u00a0")


def seconds(value: float) -> str:
    digits = 0 if value >= 10 else 1 if value >= 2 else 2
    # halves go up, as in the animation: 0.435 is 0.44
    return f"{decimal.Decimal(str(value)).quantize(decimal.Decimal(1).scaleb(-digits), decimal.ROUND_HALF_UP)} s"


def bold(text: str, yes: bool) -> str:
    return f"**{text}**" if yes else text


def share(value: float, unit: str) -> str:
    if value is None:
        return f"{WAITS} {unit}".strip()
    return f"{value} {unit}" if unit else f"{value:.2f}"


def times(ratio: float) -> str:
    """A ratio in words, always rounded down."""
    whole = int(ratio)
    return "more than twice" if whole == 2 else f"{whole} times"


def others(task: str) -> list[dict]:
    return [r for r in rows(task) if r["engine"] != "pdfblood" and not r["failed"]]


def edit_lead() -> str:
    """How many times faster than the next tool the three edits are, from the least to the most, rounded down."""
    ratios = sorted(others(t)[0]["seconds"] / one("pdfblood", t)["seconds"] for t in EDIT)
    least, most = (int(r) if r >= 2 else int(r * 10) / 10 for r in (ratios[0], ratios[-1]))
    return f"{least} times" if least == most else f"{least} to {most} times"


def top() -> str:
    """The three points at the top. Time and memory are each held against the best of the others, whichever tool that is."""
    ours = one("pdfblood", "markdown")
    fast, light = others("markdown")[0], min(others("markdown"), key=lambda r: r["peak_mb"])
    tables = QUALITY["measures"][1]["values"]
    best = [v[0] for name, v in tables.items() if name != "pdfblood"]
    next_best = share(None if None in best else max(best), "%")
    took = "about half a second" if 0.45 <= ours["seconds"] <= 0.55 else seconds(ours["seconds"])
    return "\n".join([
        f"- **Better.** Every table is exact on {share(tables['pdfblood'][0], '%')} of the business pages; the next tool measured gets {next_best}.",
        f"- **Faster.** {ours['pages']} pages to Markdown in {took}, {times(fast['seconds'] / ours['seconds'])} as fast as the next one. Merges, splits and turns "
        f"pages {edit_lead()} as fast.",
        f"- **Lighter.** One binary of {number(ours['installed_mb'])} MB: no Python, no Java, no models. That Markdown takes {number(ours['peak_mb'])} MB of memory; "
        f"the next lightest takes {number(light['peak_mb'])} MB.",
    ])


def edit() -> str:
    """The three edits side by side, fastest first by their sum; with the most memory that any of them took."""
    engines = {r["engine"]: [one(r["engine"], t) for t in EDIT] for r in rows("merge")}
    order = sorted(engines, key=lambda e: (any(r["failed"] for r in engines[e]), sum(r["seconds"] for r in engines[e])))
    best = [min(engines[e][i]["seconds"] for e in order if not engines[e][i]["failed"]) for i in range(len(EDIT))]
    least = min(max(r["peak_mb"] for r in engines[e]) for e in order)
    lines = ["| | " + " | ".join(EDIT.values()) + " | Peak memory |", "|---|" + "---|" * (len(EDIT) + 1)]
    for e in order:
        cells = [f"failed on {len(r['failed'])}" if r["failed"] else bold(short(r["seconds"]), r["seconds"] == best[i]) for i, r in enumerate(engines[e])]
        peak = max(r["peak_mb"] for r in engines[e])
        lines.append(f"| {e} | " + " | ".join(cells) + f" | {bold(f'{number(peak)} MB', peak == least)} |")
    return "\n".join(lines)


def pictures() -> str:
    """The times alone; docs/benchmark.md has the memory too."""
    lines = [f"| | All pictures of {SPEED['files']} files |", "|---|---|"]
    for i, r in enumerate(rows("pictures")):
        lines.append(f"| {r['engine']} | {bold(short(r['seconds']), i == 0) if not r['failed'] else 'failed on ' + str(len(r['failed'])) + ' files'} |")
    return "\n".join(lines)


def written() -> str:
    """Editing and pictures with all that was measured."""
    lines = ["| | | Time | Peak memory | Files written | Size of them | Version |", "|---|---|---|---|---|---|---|"]
    for task, title in {**EDIT, "pictures": "Pictures"}.items():
        group = rows(task)
        whole = [r for r in group if not r["failed"]]
        for i, r in enumerate(group):
            time = bold(short(r["seconds"]), r is whole[0]) if not r["failed"] else f"failed on {len(r['failed'])} files"
            memory = bold(f"{number(r['peak_mb'])} MB", r["peak_mb"] == min(x["peak_mb"] for x in whole))
            lines.append(f"| {title if i == 0 else ''} | {r['engine']} | {time} | {memory} | {r['files_written']} | {number(r['written_mb'])} MB | {r['version']} |")
    return "\n".join(lines)


def exact_tables() -> str:
    """Pages with every table exact, for the README. The first two measures are the same pages and the same question,
    asked of two of our commands: our cell gives both figures, and that of pdfplumber says which one it stands against.
    The spaces before % do not break."""
    by_command, by_markdown = (m["values"] for m in QUALITY["measures"][:2])
    shown = lambda v: share(v[0], "%").replace(" ", "\u00a0")
    cells = {name: shown(v) for name, v in by_markdown.items()}
    cells["pdfblood"] = f"**{shown(by_markdown['pdfblood'])}** (`tables`: **{shown(by_command['pdfblood'])}**)"
    cells["pdfplumber"] = f"{shown(by_command['pdfplumber'])} (against `tables`)"
    names = [e for e in ENGINES if e in cells]
    return "\n".join(["| | " + " | ".join(names) + " |", "|---|" + "---|" * len(names), "| Pages with every table exact | " + " | ".join(cells[n] for n in names) + " |"])


def quality() -> str:
    """Every measure with its 95 % interval, also where another tool is ahead."""
    names = [e for e in ENGINES if any(e in m["values"] for m in QUALITY["measures"])]
    lines = ["| | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for m in QUALITY["measures"]:
        values = [v[0] for v in m["values"].values()]
        best = None if None in values else max(values)
        cells = []
        for name in names:
            if name in m["values"]:
                value, low, high = m["values"][name]
                cells.append(share(None, m["unit"]) if value is None else bold(share(value, m["unit"]), value == best) + f" ({low}–{high})")
            else:
                cells.append("–")
        lines.append(f"| {m['name']} ({m['pages']} pages) | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def making() -> str:
    """How right the new files are: ours against the best of the others in the same test."""
    lines = ["| | pdfblood | Next best |", "|---|---|---|"]
    for m in QUALITY["making"]["shown"]:
        name, most = max(((n, v) for n, v in m["values"].items() if n != "pdfblood"), key=lambda pair: pair[1])
        lines.append(f"| {m['name']} | **{m['values']['pdfblood']} of {m['of']}** | {most} ({name}) |")
    return "\n".join(lines)


def counted(measures: list[dict], names: list[str]) -> str:
    """Counts of what came out right, with the best of each row bold."""
    lines = ["| | Of | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
    for m in measures:
        values = {n: m["of"] if v == "all" else v for n, v in m["values"].items()}
        best = max(v for v in values.values() if isinstance(v, int))
        lines.append(f"| {m['name']} | {m['of']:,} | " + " | ".join(bold(f"{values[n]:,}" if isinstance(values[n], int) else values[n], values[n] == best) if n in values else "–" for n in names) + " |")
    return "\n".join(lines)


def making_edits() -> str:
    m = QUALITY["making"]
    return counted([m["shown"][0], *m["edits"], m["damaged"]], ["pdfblood", "qpdf", "pypdf", "pdf-lib"])


def making_forms() -> str:
    return counted([QUALITY["making"]["shown"][1], *QUALITY["making"]["forms"]], ["pdfblood", "pypdf", "pdf-lib"])


def making_pictures() -> str:
    return counted([QUALITY["making"]["shown"][2]], ["pdfblood", "pdfimages", "PyMuPDF", "pypdf"])


def making_source() -> str:
    m = QUALITY["making"]
    return f"Measured on {m['date']}, pdfblood at `{m['build']}`, against {', '.join(f'{n} {v}' for n, v in m['versions'].items())}; pictures also against pdfimages (`-png`) and PyMuPDF."


def speed(full: bool) -> str:
    extra = " Pages per second | Version |" if full else ""
    lines = [f"| | | {SPEED['pages']} pages | Peak memory | On disk |{extra}", "|---|---|---|---|---|" + ("---|---|" if full else "")]
    for task, title in TASKS.items():
        group = rows(task)
        whole = [r for r in group if not r["failed"]]
        for i, r in enumerate(group):
            time = bold(seconds(r["seconds"]), r is whole[0]) if not r["failed"] else f"failed on {len(r['failed'])} files"
            memory = bold(f"{number(r['peak_mb'])} MB", r["peak_mb"] == min(x["peak_mb"] for x in whole))
            size = "part of Poppler" if r["installed_mb"] is None else f"{number(r['installed_mb'])} MB" + (" and Java" if r["engine"] == "opendataloader" else "")
            size = bold(size, r["installed_mb"] is not None and r["installed_mb"] == min(x["installed_mb"] for x in whole if x["installed_mb"]))
            more = f" {r['pages'] / r['seconds']:.0f} | {r['version']} |" if full else ""
            lines.append(f"| {title if i == 0 else ''} | {r['engine']} | {time} | {memory} | {size} |{more}")
    return "\n".join(lines)


def conditions() -> str:
    m = SPEED["machine"]
    runs = {r["runs"] for r in SPEED["results"]}
    many = f"medians of {runs.pop()} runs" if len(runs) == 1 else f"medians of {min(runs)} to {max(runs)} runs"
    return f"{SPEED['files']} public PDFs, {SPEED['pages']} pages, one process per file, {many}, {m['cpu']}, {' and '.join(sorted({r['date'] for r in SPEED['results']}))}, pdfblood at `{SPEED['commit']}`."


def quality_source() -> str:
    versions = "; ".join(f"{name} {version}" for name, version in QUALITY["versions"].items())
    notes = " ".join(m["note"] for m in QUALITY["measures"] if m.get("note"))
    return f"Measured on {QUALITY['date']}, default settings, against {versions}. The tables of pdfblood are those of `{QUALITY['build']}`; the whole pages and their headings were read on `{QUALITY['pages_build']}`, an earlier build of the same day. 0.2.0 reads the same, byte for byte. {notes}"


def chart_words() -> str:
    parts = [f"{r['engine']} {seconds(r['seconds'])} and {number(r['peak_mb'])} MB" for r in rows("markdown")]
    return f"![Time and peak memory to turn {SPEED['pages']} pages into Markdown: {'; '.join(parts)}]({PICTURES}/speed.svg)"


def chart() -> str:
    """Two panels of bars, one scale each: time and memory of the Markdown task."""
    ink, soft, surface, ours, others = "#191919", "#666666", "#ffffff", "#2a78d6", "#b9b9b9"
    group = [r for r in rows("markdown") if not r["failed"]]
    left, plot, step, top_y, bar = 128, 250, 34, 84, 18
    height = top_y + step * len(group) + 14
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 {height}" width="860" height="{height}" role="img" font-family="system-ui, -apple-system, Segoe UI, Helvetica, Arial, sans-serif">',
        f"<title>{SPEED['pages']} pages to Markdown: time and peak memory</title>",
        f'<rect width="860" height="{height}" rx="8" fill="{surface}"/>',
        f'<text x="20" y="30" font-size="17" font-weight="600" fill="{ink}">{SPEED["pages"]} pages to Markdown with tables</text>',
    ]
    panels = [(left, "Time, start-up of the others not counted", "seconds", seconds), (left + plot + 110, "Peak memory", "peak_mb", lambda v: f"{number(v)} MB")]
    for x, title, key, show in panels:
        out.append(f'<text x="{x}" y="{top_y - 20}" font-size="13" fill="{soft}">{title}</text>')
        most = max(r[key] for r in group)
        for i, r in enumerate(group):
            y, width = top_y + i * step, max(2.0, plot * r[key] / most)
            round_ = min(4.0, width)
            mine = r["engine"] == "pdfblood"
            weight = ' font-weight="600"' if mine else ""
            if x == left:
                out.append(f'<text x="{left - 10}" y="{y + 14}" font-size="13" text-anchor="end" fill="{ink}"{weight}>{r["engine"]}</text>')
            out.append(f'<path d="M{x} {y}h{width - round_:.1f}a{round_:.1f} {round_:.1f} 0 0 1 {round_:.1f} {round_:.1f}v{bar - 2 * round_:.1f}a{round_:.1f} {round_:.1f} 0 0 1 -{round_:.1f} {round_:.1f}h-{width - round_:.1f}z" fill="{ours if mine else others}"/>')
            out.append(f'<text x="{x + width + 7:.1f}" y="{y + 14}" font-size="13" fill="{ink}"{weight}>{show(r[key])}</text>')
        out.append(f'<path d="M{x - 0.5} {top_y - 6}V{height - 16}" stroke="#d0d0d0"/>')
    return "\n".join([*out, "</svg>", ""])


BLOCKS = {
    "top": top,
    "exact-tables": exact_tables,
    "quality-full": quality,
    "quality-source": quality_source,
    "speed": lambda: speed(False),
    "speed-full": lambda: speed(True),
    "making": making,
    "making-edits": making_edits,
    "making-forms": making_forms,
    "making-pictures": making_pictures,
    "making-source": making_source,
    "edit": edit,
    "pictures": pictures,
    "written-full": written,
    "conditions": conditions,
    "load": lambda: load(),
    "chart": chart_words,
}


def load() -> str:
    """How busy other programs kept the computer meanwhile, for those that note it."""
    seen = [r for r in SPEED["results"] if "others" in r]
    if not seen:
        return ""
    threads = sorted(x for r in seen for x in r["others"])
    averages = [x for r in seen for x in r["load"]]
    older = sorted({f"{r['engine']} ({r['task']})" for r in SPEED["results"] if "others" not in r})
    rest = f" Those of {', '.join(older)} are from {min(r['date'] for r in SPEED['results'])}, from the same computer when it was idle." if older else ""
    return (f"In the rounds of {max(r['date'] for r in seen)} other programs kept {number(threads[len(threads) // 2])} of the {SPEED['machine']['threads']} threads busy in the median and {number(threads[-1])} at most; "
            f"the load of the system was {min(averages)} to {max(averages)}. {sum(r['repeated'] for r in seen)} rounds with more were repeated.{rest}")


def animation() -> str:
    """What the animation on top shows, in words. It has to be made anew when these numbers change."""
    ours, next_ = one("pdfblood", "markdown"), one("PyMuPDF4LLM", "markdown")
    tables = QUALITY["measures"][1]["values"]
    return (f"pdfblood turns {ours['pages']} PDF pages into Markdown in {ours['seconds']:.3f} s, {times(next_['seconds'] / ours['seconds'])} faster than PyMuPDF4LLM, in {ours['peak_mb']} MB of memory, "
            f"{times(next_['peak_mb'] / ours['peak_mb'])} less. Every table is exact on {tables['pdfblood'][0]} % of the pages, against {tables['PyMuPDF4LLM'][0]} %. One {number(ours['installed_mb'])} MB binary")


def badges(text: str) -> str:
    """The numbers in the pictures on top of the README, which cannot stand in a block of their own."""
    text = re.sub(r"!\[[^\]]*\]\((\S*/demo\.gif)\)", rf"![{animation()}](\g<1>)", text)
    ours = one("pdfblood", "markdown")
    pages, size = int(ours["pages"] / ours["seconds"] / 10) * 10, number(ours["installed_mb"])
    text = re.sub(r"\[!\[\d+ pages a second to Markdown\]\((.*?)speed-\d+_", rf"[![{pages} pages a second to Markdown](\g<1>speed-{pages}_", text)
    return re.sub(r"\[!\[One [\d.]+ MB binary\]\((.*?)binary-[\d.]+_", rf"[![One {size} MB binary](\g<1>binary-{size}_", text)


def filled(text: str) -> str:
    def put(match: re.Match) -> str:
        return f"<!-- numbers: {match[1]} -->\n{BLOCKS[match[1]]()}\n<!-- end -->"

    return re.sub(r"<!-- numbers: ([a-z-]+) -->\n.*?<!-- end -->", put, badges(text), flags=re.S)


def main() -> None:
    check = "--check" in sys.argv[1:]
    wanted = {ROOT / "docs" / "speed.svg": chart()}
    for name in ("README.md", "docs/benchmark.md"):
        wanted[ROOT / name] = filled((ROOT / name).read_text())
    for path, text in wanted.items():
        if not path.is_file() or path.read_text() != text:
            if check:
                sys.exit(f"{path.relative_to(ROOT)} does not show the numbers of benchmark/*.json: run python3 benchmark/render.py")
            path.write_text(text)
    if any(WAITS in text for text in wanted.values()):
        print("numbers: the ones shown as ?? are still to come (benchmark/quality.json)")
    print("numbers: README.md, docs/benchmark.md and docs/speed.svg are up to date")


if __name__ == "__main__":
    main()
