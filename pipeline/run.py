"""Classify every signal for one or more months and update data/signals.json.

    python pipeline/run.py                                  # the last complete month
    python pipeline/run.py --from 2026-04 --to 2026-09      # a range; months before the last complete month are marked backfill
    python pipeline/run.py --period 2026-09 --dry-run      # print the evidence, call no LLM, write nothing
    python pipeline/run.py --overall-only                   # recompute the overall reading and share text from data/signals.json (no fetch, no LLM)
    python pipeline/run.py --from 2026-04 --reuse-cache     # answer each fetch from the source cache where it can (a rerun with the same evidence)

The source cache (SIGNALS_CACHE_DIR, default cache/ at the repository root) keeps every response and the stored
feed items between runs; see source_cache.py.

Exit codes: 0 every signal classified; 3 incomplete: some signals failed to classify or had no
source data (the rest were written); 4 nothing was written because no source returned data. Any other non-zero code is a crash.
If RUN_SUMMARY is set, a Markdown summary of the run (including failed sources) is written there.
"""

import argparse
import json
import os
import re
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import source_cache
from classify_signals import build_prompt, checker, classify
from fetch_sources import collect, own_sources, prev_month
from overall import newest, overall_by_period
from share import share_text
import feed

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "signals.json"
EVIDENCE = ROOT / "data" / "evidence"
MAX_LINKS = 6
MAX_MONTHS = 12  # a typo like --from 2000-01 would otherwise be ~1,600 LLM calls
EXIT_PARTIAL, EXIT_NO_DATA = 3, 4


def load_config():
    with open(Path(__file__).with_name("config.toml"), "rb") as f:
        config = tomllib.load(f)
    llm = config["llm"]
    for key in ("provider", "model", "effort", "base_url"):
        llm[key] = os.environ.get(f"SIGNALS_LLM_{key.upper()}") or llm.get(key)
    return config


def month(value):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value or ""):
        raise argparse.ArgumentTypeError(f"expected YYYY-MM, got {value!r}")
    return value


def months(start, end):
    out, p = [], end
    while p >= start:
        out.append(p)
        p = prev_month(p)
    return out[::-1]


def last_complete_month(today):
    return prev_month(f"{today.year}-{today.month:02d}")


def public_signals(signals):
    """The signal definitions published in signals.json, from config.toml."""
    return [{k: s[k] for k in ("id", "name", "accelerating", "slowing")} for s in signals]


def merge(doc, new_entries, signals, now):
    """Replace entries with the same (signal, period); drop sample entries once real data arrives."""
    old = [] if doc.get("sample") else doc.get("entries", [])
    keys = {(e["signal"], e["period"]) for e in new_entries}
    order = {s["id"]: i for i, s in enumerate(signals)}
    entries = [e for e in old if (e["signal"], e["period"]) not in keys] + new_entries
    entries.sort(key=lambda e: (e["period"], order.get(e["signal"], 99)))
    history = overall_by_period(entries, [s["id"] for s in signals])
    return {
        "schema": 1,
        "updated": now,
        "sample": False,
        "period": "month",
        "overall": newest(history),
        "overall_by_period": history,
        "share": share_text(entries, signals, newest(history)),
        "signals": public_signals(signals),
        "entries": entries,
    }


def summary(periods, written, failed_signals, failed_sources, no_data):
    lines = [f"Months: {periods[0]} to {periods[-1]}. Entries written: {written}."]
    if failed_signals:
        lines.append("\n**Signals that failed to classify:**")
        lines += [f"- {p} {s}: {err}" for p, s, err in failed_signals]
    if no_data:
        lines.append("\n**No reading (every source failed):**")
        lines += [f"- {p} {s}" for p, s in no_data]
    if failed_sources:
        lines.append("\n**Sources that failed or were skipped** (the signal was classified without them):")
        lines += [f"- {p} {s}: {', '.join(srcs)}" for (p, s), srcs in failed_sources.items()]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", type=month)
    ap.add_argument("--from", dest="start", type=month)
    ap.add_argument("--to", dest="end", type=month)
    ap.add_argument("--force", action="store_true", help=f"allow more than {MAX_MONTHS} months")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--overall-only", action="store_true", help="recompute the overall reading from data/signals.json: no fetching, no model call")
    ap.add_argument("--reuse-cache", action="store_true", help="answer each fetch from the source cache when it holds a response")
    args = ap.parse_args(argv)

    if args.overall_only:
        doc = json.loads(DATA.read_text())
        signals = load_config()["signals"]
        history = overall_by_period(doc["entries"], [s["id"] for s in signals])
        doc.update(overall=newest(history), overall_by_period=history, share=share_text(doc["entries"], signals, newest(history)),
                   signals=public_signals(signals))
        DATA.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
        feed.write(doc, DATA.parent / "feed.xml")
        print(f"Overall recomputed for {len(history)} months.")
        return 0

    latest = last_complete_month(datetime.now(timezone.utc))
    if args.period:
        periods = [args.period]
    else:
        start = args.start or args.end or latest
        periods = months(start, args.end or latest)
    if not periods or periods[-1] > latest:
        ap.error(f"periods must be complete months, the latest is {latest}")
    if len(periods) > MAX_MONTHS and not args.force:
        ap.error(f"{len(periods)} months requested; the limit is {MAX_MONTHS} without --force")

    config = load_config()
    signals, llm = config["signals"], config["llm"]
    source_cache.start(os.environ.get("SIGNALS_CACHE_DIR") or ROOT / "cache", reuse=args.reuse_cache)
    new_entries, failed_signals, no_data, failed_sources = [], [], [], {}

    for period in periods:
        run = "backfill" if period < latest else "scheduled"
        # keep evidence of readings retained from earlier runs; replace a signal's only when it classifies again
        path = EVIDENCE / f"{period}.json"
        evidence_out = json.loads(path.read_text()) if path.exists() else {}
        for signal in signals:
            evidence = collect(signal, period, config.get("broad", []))
            links = list({link["url"]: link for part in evidence for link in part["links"]}.values())
            prompt = build_prompt(signal, period, evidence, links)
            if args.dry_run:
                print(prompt, end="\n\n")
                continue
            failed = [part["source"] for part in evidence if part["status"] == "failed"]
            if all(part["status"] == "failed" for part in own_sources(evidence)):
                no_data.append((period, signal["id"]))
                print(f"{period} {signal['id']}: every source failed; leaving it as no reading")
                continue
            if failed:
                failed_sources[(period, signal["id"])] = sorted(set(failed))
            try:
                result, served_by = classify(llm, prompt, check=checker(links))
            except Exception as e:  # noqa: BLE001 - keep the other signals; reported in the exit code and summary
                failed_signals.append((period, signal["id"], f"{type(e).__name__}: {e}"))
                print(f"{period} {signal['id']}: FAILED {type(e).__name__}: {e}", file=sys.stderr)
                continue
            evidence_out[signal["id"]] = prompt
            # The links the reading cites; if it cites none, the first links of the signal's own sources.
            cited = result.pop("sources", None) or [link for part in own_sources(evidence) for link in part["links"]][:MAX_LINKS]
            new_entries.append({
                "signal": signal["id"],
                "period": period,
                **result,
                "sources": cited,
                "provider": llm["provider"],
                "model": served_by,
                "run": run,
                "classified_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
            print(f"{period} {signal['id']}: {result['status']} ({result['confidence']}/5)")
        if not args.dry_run:
            EVIDENCE.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(evidence_out, indent=2, ensure_ascii=False) + "\n")

    if args.dry_run:
        return 0
    if new_entries:
        doc = json.loads(DATA.read_text()) if DATA.exists() else {}
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        doc = merge(doc, new_entries, signals, now)
        DATA.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
        feed.write(doc, DATA.parent / "feed.xml")

    text = summary(periods, len(new_entries), failed_signals, failed_sources, no_data)
    print(text)
    if os.environ.get("RUN_SUMMARY"):
        Path(os.environ["RUN_SUMMARY"]).write_text(text + "\n")
    if not new_entries:
        return EXIT_NO_DATA
    return EXIT_PARTIAL if failed_signals or no_data else 0


if __name__ == "__main__":
    sys.exit(main())
