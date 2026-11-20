"""Score the Gemini extractor against the sample set.

Usage (key from .env.local):
    set -a; source .env.local; set +a
    uv run python scripts/eval_extraction.py [--model MODEL] [--samples DIR] [--limit N]

Each photo goes through the same image pipeline as an upload, then through
the extractor; the result is validated and compared with
scripts/samples_expected.json. Writes a report to
docs/eval/extraction-<date>-<model>.md and prints the summary.
"""

import argparse
import datetime as dt
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.extract import GeminiExtractor  # noqa: E402
from app.images import _color_name, process_upload  # noqa: E402
from app.models import GarmentAttributes  # noqa: E402

FIELDS = ["category", "main_color", "pattern", "warmth", "formality"]
TARGETS = {"category": 0.9, "main_color": 0.8, "warmth": 0.7, "formality": 0.7}


def color_key(hex_value: str) -> str:
    value = hex_value.lstrip("#")
    if len(value) == 3:
        value = "".join(char * 2 for char in value)
    r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
    return _color_name(r, g, b)


def score(attrs: GarmentAttributes, expected: dict) -> dict[str, bool]:
    checks = {
        "category": attrs.category.value in expected["category"],
        "main_color": color_key(attrs.colors[0].hex) in expected["main_color"],
        "pattern": attrs.pattern.value in expected["pattern"],
        "warmth": expected["warmth"][0] <= attrs.warmth <= expected["warmth"][1],
        "formality": expected["formality"][0] <= attrs.formality <= expected["formality"][1],
    }
    if "water_resistant" in expected:
        checks["water_resistant"] = attrs.water_resistant == expected["water_resistant"]
    return checks


def run_one(extractor: GeminiExtractor, photo: Path, workdir: Path) -> dict:
    full, _ = process_upload(photo.read_bytes(), workdir)
    raw = (workdir / full).read_bytes()
    for attempt in range(4):
        started = time.monotonic()
        try:
            result = extractor.extract(workdir / full, raw, "en")
            seconds = time.monotonic() - started
            return {"attrs": GarmentAttributes.model_validate(result), "seconds": seconds}
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if (code != 429 and code < 500) or attempt == 3:
                return {"error": f"HTTP {code}"}
            time.sleep(10 * (attempt + 1))
        except httpx.TransportError as exc:
            if attempt == 3:
                return {"error": f"{type(exc).__name__}"}
            time.sleep(10 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001 - report, do not abort the run
            return {"error": f"{type(exc).__name__}: {exc}"[:200]}
    return {"error": "gave up"}


def main() -> None:
    parser = argparse.ArgumentParser()
    default_model = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
    parser.add_argument("--model", default=default_model)
    parser.add_argument("--samples", type=Path, default=ROOT / "samples")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    expected = json.loads((ROOT / "scripts" / "samples_expected.json").read_text())
    expected.pop("_doc")
    names = sorted(name for name in expected if (args.samples / f"{name}.jpg").exists())
    if args.limit:
        names = names[: args.limit]
    if not names:
        sys.exit(f"no sample photos in {args.samples}; run scripts/fetch_samples.py first")

    extractor = GeminiExtractor(os.environ["GEMINI_API_KEY"], args.model)
    workdir = Path(tempfile.mkdtemp())

    with ThreadPoolExecutor(args.workers) as pool:
        results = dict(zip(names, pool.map(
            lambda name: run_one(extractor, args.samples / f"{name}.jpg", workdir), names
        ), strict=True))

    rows, totals = [], {field: [0, 0] for field in [*FIELDS, "water_resistant"]}
    for name in names:
        result = results[name]
        if "error" in result:
            rows.append(f"| {name} | – | – | – | – | – | {result['error']} |")
            for field in FIELDS:
                totals[field][1] += 1
            continue
        attrs, checks = result["attrs"], score(result["attrs"], expected[name])
        for field, ok in checks.items():
            totals[field][0] += ok
            totals[field][1] += 1

        def cell(field, shown, checks=checks):
            return shown if checks[field] else f"**{shown}** ✗"

        rows.append(
            f"| {name} | {cell('category', attrs.category.value)} "
            f"| {cell('main_color', color_key(attrs.colors[0].hex))} "
            f"| {cell('pattern', attrs.pattern.value)} | {cell('warmth', attrs.warmth)} "
            f"| {cell('formality', attrs.formality)} | {attrs.subcategory} |"
        )

    seconds = [r["seconds"] for r in results.values() if "seconds" in r]
    summary = []
    for field, (ok, total) in totals.items():
        if not total:
            continue
        share = ok / total
        target = TARGETS.get(field)
        verdict = ""
        if target is not None:
            verdict = " ✓" if share >= target else f" ✗ (target {target:.0%})"
        summary.append(f"| {field} | {ok}/{total} | {share:.0%}{verdict} |")

    today = dt.date.today().isoformat()
    report = "\n".join([
        f"# Extraction eval — {args.model} — {today}",
        "",
        f"{len(names)} samples, median latency "
        f"{sorted(seconds)[len(seconds) // 2]:.1f} s." if seconds else "",
        "",
        "| field | correct | share |",
        "|---|---|---|",
        *summary,
        "",
        "Wrong values are **bold** with ✗.",
        "",
        "| sample | category | main colour | pattern | warmth | formality | subcategory |",
        "|---|---|---|---|---|---|---|",
        *rows,
        "",
    ])
    out = ROOT / "docs" / "eval" / f"extraction-{today}-{args.model}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report)
    print("\n".join(report.splitlines()[:12 + len(summary)]))
    print(f"\nreport: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
