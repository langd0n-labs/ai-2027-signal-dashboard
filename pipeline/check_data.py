"""Check data/signals.json against docs/data-format.md. This is the required check on data PRs.

    python pipeline/check_data.py [path]      # exit 0 if valid, 1 with a list of problems if not
"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from classify_signals import MAX_JUSTIFICATION, STATUSES
from fetch_sources import ALLOWED_HOSTS
from overall import newest, overall_by_period

PERIOD = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
ENTRY_KEYS = {"signal", "period", "status", "justification", "confidence", "sources", "provider", "model", "run", "classified_at"}


def problems(doc):
    out = []
    if doc.get("schema") != 1:
        out.append(f"schema is {doc.get('schema')!r}, expected 1")
    if doc.get("sample") is not False:
        out.append("sample must be false for pipeline output")
    if doc.get("period") != "month":
        out.append("period must be 'month'")
    signal_ids = {s.get("id") for s in doc.get("signals", [])}
    if not signal_ids:
        out.append("no signals")
    entries = doc.get("entries", [])
    if not entries:
        out.append("no entries: the run produced nothing")
    seen = set()
    for i, e in enumerate(entries):
        where = f"entries[{i}]"
        missing = ENTRY_KEYS - e.keys()
        if missing:
            out.append(f"{where}: missing {sorted(missing)}")
            continue
        if e["signal"] not in signal_ids:
            out.append(f"{where}: unknown signal {e['signal']!r}")
        if not isinstance(e["period"], str) or not PERIOD.fullmatch(e["period"]):
            out.append(f"{where}: bad period {e['period']!r}")
        if (e["signal"], e["period"]) in seen:
            out.append(f"{where}: duplicate {e['signal']} {e['period']}")
        seen.add((e["signal"], e["period"]))
        if e["status"] not in STATUSES:
            out.append(f"{where}: bad status {e['status']!r}")
        if e["confidence"] not in (1, 2, 3, 4, 5):
            out.append(f"{where}: bad confidence {e['confidence']!r}")
        if not isinstance(e["justification"], str) or not e["justification"].strip() or len(e["justification"]) > MAX_JUSTIFICATION:
            out.append(f"{where}: justification empty or longer than {MAX_JUSTIFICATION} characters")
        if e["run"] not in ("backfill", "scheduled"):
            out.append(f"{where}: bad run {e['run']!r}")
        for link in e["sources"]:
            url = link.get("url", "")
            if urlsplit(url).scheme != "https" or urlsplit(url).hostname not in ALLOWED_HOSTS:
                out.append(f"{where}: source link not on an allowed host: {url!r}")
    expected = overall_by_period(entries, [s.get("id") for s in doc.get("signals", [])])
    if doc.get("overall_by_period") != expected:
        out.append("overall_by_period does not match the entries (run: python pipeline/run.py --overall-only)")
    if doc.get("overall") != newest(expected):
        out.append("overall is not the newest month's overall")
    return out


BRIEF_TEXT = ("short_version", "what_happened", "what_would_change")
MONTHLY_TEXT = ("headline", "month_paragraph", "across_signals")


def brief_problems(brief, period, signal_ids):
    """Check one data/briefs/YYYY-MM.json. Model text may be None (dropped); the site shows it as unavailable."""
    out = []
    if brief.get("schema") != 1:
        out.append(f"schema is {brief.get('schema')!r}, expected 1")
    if brief.get("period") != period:
        out.append(f"period {brief.get('period')!r} does not match the file name")
    signals = brief.get("signals")
    if not isinstance(signals, dict) or not signals:
        return out + ["signals must be a non-empty object"]
    for sid, part in signals.items():
        if sid not in signal_ids:
            out.append(f"unknown signal {sid!r}")
        if not isinstance(part, dict):
            out.append(f"{sid}: not an object")
            continue
        for k in BRIEF_TEXT:
            if part.get(k) is not None and not isinstance(part[k], str):
                out.append(f"{sid}.{k}: not a string")
        for f in part.get("figures") or []:
            if not isinstance(f.get("label"), str) or not isinstance(f.get("value"), (int, float)):
                out.append(f"{sid}: bad figure {f.get('label')!r}")
        for n in part.get("news") or []:
            url = n.get("url")
            if url is not None and (urlsplit(url).scheme != "https" or urlsplit(url).hostname not in ALLOWED_HOSTS):
                out.append(f"{sid}: news link not on an allowed host: {url!r}")
    monthly = brief.get("monthly")
    if monthly is not None:
        if not isinstance(monthly, dict):
            out.append("monthly: not an object")
        else:
            for k in MONTHLY_TEXT:
                if monthly.get(k) is not None and not isinstance(monthly[k], str):
                    out.append(f"monthly.{k}: not a string")
            if not isinstance(monthly.get("watch_next", []), list) or len(monthly.get("watch_next", [])) > 3:
                out.append("monthly.watch_next: not a list of at most 3")
            sums = monthly.get("signal_summaries", {})
            if not isinstance(sums, dict) or not all(isinstance(v, str) for v in sums.values()):
                out.append("monthly.signal_summaries: not an object of strings")
    for t in brief.get("thin_evidence") or []:
        if t.get("signal") not in signal_ids or t.get("confidence") not in (1, 2):
            out.append(f"bad thin_evidence item {t!r}")
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    path = Path(argv[0]) if argv else Path(__file__).resolve().parent.parent / "data" / "signals.json"
    try:
        doc = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        print(f"cannot read {path}: {e}")
        return 1
    found = problems(doc)
    ids = {s.get("id") for s in doc.get("signals", [])}
    for f in sorted((path.parent / "briefs").glob("*.json")):
        try:
            found += [f"{f.name}: {p}" for p in brief_problems(json.loads(f.read_text()), f.stem, ids)]
        except (OSError, json.JSONDecodeError) as e:
            found.append(f"{f.name}: cannot read: {e}")
    for p in found:
        print(p)
    print(f"{path}: {'OK' if not found else f'{len(found)} problem(s)'}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
