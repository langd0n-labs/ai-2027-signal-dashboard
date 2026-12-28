"""Write the monthly briefs: one per signal plus one across all signals, into data/briefs/YYYY-MM.json.

    python pipeline/briefs.py                       # the last complete month
    python pipeline/briefs.py --period 2026-11      # one past month (the only way to backfill a brief)
    python pipeline/briefs.py --period 2026-11 --dry-run   # print the prompts, call no model, write nothing

Reads data/signals.json and data/evidence/YYYY-MM.json, so it fetches nothing. One model call per
signal plus one for the monthly brief (a failed or ungrounded answer is retried once). Numbers,
charts, headlines and the thin-evidence list are computed here from the evidence, never by the model.
A failure is logged and leaves that part of the brief empty; the exit code is 0 unless the arguments are bad.

Grounding: every number in model-written text must appear in the prompt the model was given (that
month's evidence and classification), not in the instructions. A date must appear as that date; the
day and month inside a date do not count as numbers the model may use. A failing field is retried
once, then dropped. This catches invented figures; it cannot tell whether a real figure is attached to
the right fact, so the site marks every model-written block as unreviewed.
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import feed
from classify_signals import classify
from fetch_sources import prev_month
from run import ROOT, EVIDENCE, DATA, last_complete_month, load_config, month

BRIEFS = ROOT / "data" / "briefs"
HISTORY = 8  # months in a chart and the status strip

# A leading minus counts only at the start of a token, so "2026-11" is 2026 and 11 but " -0.382" is negative.
NUMBER = re.compile(r"(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?|\d+(?:,\d{3})*(?:\.\d+)?")


def numbers(text):
    return {float(n.replace(",", "")) for n in NUMBER.findall(text)}


DATE = re.compile(r"(?<![\w-])\d{4}-\d{2}(?:-\d{2})?(?![\w-])")
SCENARIO_YEAR = 2027.0  # "AI 2027" is the scenario's name, not a figure


def ungrounded(texts, prompt):
    """{path: [numbers or dates]} for each text containing a number or date that is not in the prompt.

    Pass the user prompt only: numbers in the instructions (character limits) are not evidence. Dates are
    matched whole, so the day and month inside "2026-11-03" do not make 3 or 11 a known number; a date's
    year does count, so "November 2026" passes."""
    dates = set(DATE.findall(prompt))
    known = numbers(DATE.sub(" ", prompt)) | {float(d[:4]) for d in dates} | {SCENARIO_YEAR}
    bad = {}
    for path, text in texts:
        extra = sorted(n for n in numbers(DATE.sub(" ", text)) if n not in known)
        extra += sorted(d for d in set(DATE.findall(text)) if d not in dates)
        if extra:
            bad[path] = extra
    return bad


# --- model calls -----------------------------------------------------------------------------------

RULES = """You write briefs for a public dashboard that tracks whether the world is moving toward the "AI 2027" scenario. Readers are general, not specialists.

Rules:
- Use only the evidence and classification given. Do not use anything you know about events after the month, and do not guess what an unavailable source would have shown.
- Every number must be copied exactly as it is written in the evidence or classification. Do not add, subtract, round, convert, or estimate. If a number you want is not written there, leave it out and describe the direction in words instead.
- Counts of news stories and documents reflect attention, not outcomes.
- Plain sentences, no hype, no bullet characters, no markdown."""

SIGNAL_SYSTEM = RULES + """

Write a brief for one signal in one month:
- short_version: the reading in one or two sentences, at most 300 characters.
- what_happened: one or two short paragraphs separated by a blank line, at most 900 characters: what the evidence shows and how it compares with earlier months.
- what_would_change: one or two sentences, at most 300 characters: what evidence would move the reading to a different status."""

MONTHLY_SYSTEM = RULES + """

Write the all-signals brief for one month from the five signals' evidence and classifications:
- headline: one plain sentence, at most 120 characters.
- month_paragraph: one paragraph, at most 900 characters.
- signal_summaries: for each signal, two or three sentences, at most 450 characters.
- across_signals: where the signals agree or pull against each other (for example labor against economy), at most 700 characters.
- watch_next: up to 3 short items, each at most 160 characters. Only things the evidence itself names, such as a scheduled data release or an unresolved event. If the evidence names none, return an empty list."""

LIMITS = {"short_version": 300, "what_happened": 900, "what_would_change": 300, "headline": 120,
          "month_paragraph": 900, "across_signals": 700}


def _string(out, key, limit):
    v = out.get(key)
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"empty {key}")
    if len(v) > limit * 1.25:  # the prompt asks for `limit`; only reject a clear overrun
        raise ValueError(f"{key} longer than {limit} characters")
    return v.strip()


def check_signal(out):
    return {k: _string(out, k, LIMITS[k]) for k in ("short_version", "what_happened", "what_would_change")}


def check_monthly(ids):
    def check(out):
        items = out.get("watch_next")
        if not isinstance(items, list) or not all(isinstance(i, str) and i.strip() for i in items):
            raise ValueError("bad watch_next")
        sums = out.get("signal_summaries")
        if not isinstance(sums, dict):
            raise ValueError("bad signal_summaries")
        return {
            "headline": _string(out, "headline", LIMITS["headline"]),
            "month_paragraph": _string(out, "month_paragraph", LIMITS["month_paragraph"]),
            "signal_summaries": {i: _string(sums, i, 450) for i in ids},
            "across_signals": _string(out, "across_signals", LIMITS["across_signals"]),
            "watch_next": [i.strip() for i in items][:3],
        }
    return check


def _obj(**props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


STR = {"type": "string"}
SIGNAL_SCHEMA = _obj(short_version=STR, what_happened=STR, what_would_change=STR)


def monthly_schema(ids):
    return _obj(headline=STR, month_paragraph=STR, signal_summaries=_obj(**{i: STR for i in ids}),
                across_signals=STR, watch_next={"type": "array", "items": STR})


def texts(out):
    """(path, text) for every string in a brief part, e.g. ("signal_summaries.labor", "...")."""
    for k, v in out.items():
        if isinstance(v, str):
            yield k, v
        elif isinstance(v, dict):
            yield from ((f"{k}.{kk}", vv) for kk, vv in v.items() if isinstance(vv, str))
        elif isinstance(v, list):
            yield from ((f"{k}.{i}", vv) for i, vv in enumerate(v) if isinstance(vv, str))


def drop(out, paths):
    """Remove the failing fields: a string becomes None, list items and summaries are removed."""
    out = json.loads(json.dumps(out))
    for path in sorted(paths, reverse=True):
        key, _, sub = path.partition(".")
        if not sub:
            out[key] = None
        elif isinstance(out[key], list):
            out[key][int(sub)] = None
        else:
            out[key].pop(sub, None)
    for key, v in out.items():
        if isinstance(v, list):
            out[key] = [i for i in v if i is not None]
    return out


def generate(llm, prompt, system, schema, check, what, log):
    """Return (fields, served_by), or None when both attempts failed. Retries once on an error or an
    ungrounded number; if the retry is still ungrounded the failing fields are dropped and logged."""
    feedback, last = "", None
    for _ in range(2):
        try:
            out, served = classify(llm, prompt + feedback, system, schema, check)
        except Exception as e:  # noqa: BLE001 - a brief must never fail the run
            log(f"{what}: {type(e).__name__}: {e}")
            continue
        bad = ungrounded(texts(out), prompt)
        if not bad:
            return out, served
        last = out, served, bad
        feedback = "\n\nYour previous answer contained numbers that are not in the evidence: " + \
            "; ".join(f"{', '.join(n if isinstance(n, str) else f'{n:g}' for n in v)} (in {k})" for k, v in bad.items()) + \
            ". Rewrite it without them."
    if last is None:
        return None
    out, served, bad = last
    log(f"{what}: dropped fields with numbers not in the evidence: {sorted(bad)}")
    return drop(out, bad), served


# --- deterministic parts, from the evidence text ---------------------------------------------------------

FRED = re.compile(r"^FRED (\S+), (.+?)\. Observations by date: (.*)$")
OBS = re.compile(r"(\d{4}-\d{2}-\d{2}): (-?\d+(?:\.\d+)?)")
COUNT = re.compile(r"^(.*): (-?\d+(?:\.\d+)?) this month, (-?\d+(?:\.\d+)?) the month before\.$")
STORY = re.compile(r"^- (.+) \((\d+) points, (\d{4}-\d{2}-\d{2})\)$")
UNAVAILABLE = re.compile(r"^(.+?): unavailable for this period")


def short_label(label):
    return re.split(r" matching | \(", label)[0]


def parse_evidence(text):
    """Figures with a latest and prior value, the Hacker News headlines, and sources marked unavailable."""
    figures, stories, unavailable = [], {}, []
    for line in text.split("\n"):
        if m := FRED.match(line):
            obs = [[d, float(v)] for d, v in OBS.findall(m[3])]
            if obs:
                figures.append({"label": m[2], "as_of": obs[-1][0], "value": obs[-1][1],
                                "prior": obs[-2][1] if len(obs) > 1 else None, "series": obs, "kind": "fred"})
        elif m := COUNT.match(line):
            figures.append({"label": short_label(m[1]), "value": float(m[2]), "prior": float(m[3]), "series": [], "kind": "count",
                            "key": m[1]})
        elif m := STORY.match(line):
            stories.setdefault(m[1], {"title": m[1], "points": int(m[2]), "date": m[3]})
        elif m := UNAVAILABLE.match(line):
            unavailable.append(m[1])
    news = sorted(stories.values(), key=lambda s: -s["points"])
    return figures, news, unavailable


def with_history(figures, signal_id, period, evidence_for):
    """Give each count figure its series: the same figure in the evidence of earlier months."""
    for f in figures:
        if f["kind"] != "count":
            continue
        pts, p = [], period
        for _ in range(HISTORY):
            ev = evidence_for(p)
            if ev and signal_id in ev:
                match = next((g for g in parse_evidence(ev[signal_id])[0] if g.get("key") == f["key"]), None)
                if match:
                    pts.append([p, match["value"]])
            p = prev_month(p)
        f["series"] = pts[::-1]
    for f in figures:
        f.pop("key", None)
    return figures


def describe_evidence(figures, news, unavailable):
    parts = []
    fred = sum(f["kind"] == "fred" for f in figures)
    counts = sum(f["kind"] == "count" for f in figures)
    if fred:
        parts.append(f"{fred} economic data series")
    if counts:
        parts.append(f"{counts} monthly count{'s' if counts != 1 else ''}")
    parts.append(f"{len(news)} Hacker News headline{'s' if len(news) != 1 else ''}" if news else "no Hacker News headlines")
    out = ", ".join(parts)
    return out + (f"; unavailable: {', '.join(unavailable)}" if unavailable else "")


def signal_part(text, signal_id, period, evidence_for, sources):
    figures, news, unavailable = parse_evidence(text)
    figures = with_history(figures, signal_id, period, evidence_for)
    urls = {s.get("title"): s.get("url") for s in sources}
    for n in news[:8]:
        n["url"] = urls.get(n["title"])
    figures = figures[:3]
    chart = next((f for f in figures if len(f["series"]) >= 3), None)
    return {"figures": figures, "chart": chart["label"] if chart else None, "news": news[:8],
            "evidence_summary": describe_evidence(figures, news, unavailable)}


# --- build -----------------------------------------------------------------------------------------------

def classification_block(entry, previous):
    last = f"Last month's status: {previous['status']}." if previous else "No reading last month."
    return (f"\n\nOur classification of this signal for this month: {entry['status']}, confidence {entry['confidence']} of 5.\n"
            f"Reason: {entry['justification']}\n{last}")


def build(period, doc, signals, llm, max_tokens, evidence_for, log=print, dry_run=False):
    evidence = evidence_for(period) or {}
    entries = {e["signal"]: e for e in doc["entries"] if e["period"] == period}
    previous = {e["signal"]: e for e in doc["entries"] if e["period"] == prev_month(period)}
    ids = [s["id"] for s in signals if s["id"] in entries and s["id"] in evidence]
    llm = {**llm, "ollama_cap": max(max_tokens), "ollama_num_ctx": 16384}
    served, parts, prompts = set(), {}, {}

    for sid in ids:
        e = entries[sid]
        prompts[sid] = evidence[sid] + classification_block(e, previous.get(sid))
        part = signal_part(evidence[sid], sid, period, evidence_for, e.get("sources", []))
        parts[sid] = part
        if dry_run:
            continue
        got = generate({**llm, "max_tokens": max_tokens[0]}, prompts[sid], SIGNAL_SYSTEM, SIGNAL_SCHEMA, check_signal, f"{period} {sid}", log)
        if got:
            part.update(got[0])
            served.add(got[1])

    overall = (doc.get("overall_by_period") or {}).get(period)
    monthly = None
    if ids:
        names = {s["id"]: s["name"] for s in signals}
        prompt = "\n\n".join([f"Month: {period}", "Overall reading: " + (f"{overall['status']}. {overall['justification']}" if overall else "none")]
                             + [f"=== {names[i]} ===\n{prompts[i]}" + (f"\nShort version: {parts[i]['short_version']}" if parts[i].get("short_version") else "")
                                for i in ids])
        if dry_run:
            print(prompt)
        else:
            got = generate({**llm, "max_tokens": max_tokens[1]}, prompt, MONTHLY_SYSTEM, monthly_schema(ids), check_monthly(ids), f"{period} monthly", log)
            if got:
                monthly = got[0]
                served.add(got[1])

    thin = [{"signal": i, "confidence": entries[i]["confidence"], "evidence": parts[i]["evidence_summary"]}
            for i in ids if entries[i]["confidence"] <= 2]
    return {
        "schema": 1,
        "period": period,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "provider": llm["provider"],
        "model": ", ".join(sorted(served)),
        "signals": parts,
        "monthly": monthly,
        "thin_evidence": thin,
    }, bool(served)


def model_fields(brief):
    """How many model-written strings a brief holds."""
    parts = [p for p in (brief.get("signals") or {}).values()] + [brief.get("monthly") or {}]
    return sum(1 for part in parts for k, v in texts({k: v for k, v in part.items() if k in MODEL_KEYS}))


MODEL_KEYS = {"short_version", "what_happened", "what_would_change", "headline", "month_paragraph", "signal_summaries", "across_signals", "watch_next"}


def evidence_loader(directory):
    cache = {}

    def load(p):
        if p not in cache:
            path = directory / f"{p}.json"
            cache[p] = json.loads(path.read_text()) if path.exists() else None
        return cache[p]
    return load


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", type=month, help="one month, default the last complete month")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    latest = last_complete_month(datetime.now(timezone.utc))
    period = args.period or latest
    if period > latest:
        ap.error(f"periods must be complete months, the latest is {latest}")

    config = load_config()
    doc = json.loads(DATA.read_text())
    cfg = config.get("briefs", {})
    brief, any_text = build(period, doc, config["signals"], config["llm"], (cfg.get("max_tokens", 3000), cfg.get("monthly_max_tokens", 6000)),
                            evidence_loader(EVIDENCE), log=lambda m: print(f"brief: {m}", file=sys.stderr), dry_run=args.dry_run)
    if args.dry_run:
        return 0
    if not brief["signals"] or not any_text:
        print(f"brief: nothing written for {period} (no evidence or no model text)")
        return 0
    BRIEFS.mkdir(parents=True, exist_ok=True)
    path = BRIEFS / f"{period}.json"
    if path.exists():
        try:
            old = model_fields(json.loads(path.read_text()))
        except (OSError, ValueError):
            old = 0
        if model_fields(brief) < old:
            print(f"brief: kept the existing {path.name}: the new one has fewer model-written fields")
            return 0
    path.write_text(json.dumps(brief, indent=2, ensure_ascii=False) + "\n")
    print(f"brief: wrote data/briefs/{period}.json")
    feed.write(doc, DATA.parent / "feed.xml")  # the feed carries the brief's first paragraph
    return 0


if __name__ == "__main__":
    sys.exit(main())
