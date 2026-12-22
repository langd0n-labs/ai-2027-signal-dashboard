"""The overall reading: the "margin of 2" rule. Deterministic, no model call.

Per month, count accelerating (a) and stabilizing (s) among the signals. Overall is accelerating
if a - s >= 2, stabilizing if s - a >= 2, otherwise unclear. Unclear and no_change count for neither side.
A month with fewer readings than signals has no overall (None); a no_change entry is a reading.

The clock is cumulative: it shows where we are, not this month's direction. It starts at START_SECONDS
to midnight before the first month. Each complete month moves it STEP_SECONDS closer for every signal
accelerating and STEP_SECONDS back for every signal stabilizing; unclear and no_change do not move it.
It stops at midnight (0). A month without an overall reading does not move it.
"""

MARGIN = 2
START_SECONDS = 15 * 60
STEP_SECONDS = 30


def overall_for(statuses):
    """statuses: one status per signal. Returns {"status", "justification"}."""
    n = {s: statuses.count(s) for s in ("accelerating", "stabilizing", "unclear", "no_change")}
    diff = n["accelerating"] - n["stabilizing"]
    counts = f"{n['accelerating']} accelerating, {n['stabilizing']} stabilizing, {n['unclear']} unclear"
    if n["no_change"]:
        counts += f", {n['no_change']} no change"  # counts for neither side, like unclear
    if abs(diff) >= MARGIN:
        status = "accelerating" if diff > 0 else "stabilizing"
        return {"status": status, "justification": f"{counts}: {status} leads by {abs(diff)}."}
    if diff == 0:
        why = f"accelerating and stabilizing are level; a lead of {MARGIN} is needed."
    else:
        why = f"{'accelerating' if diff > 0 else 'stabilizing'} leads by 1, short of the {MARGIN} needed."
    return {"status": "unclear", "justification": f"{counts}: {why}"}


def overall_by_period(entries, signal_ids):
    """{period: overall or None} for every period in entries, oldest first.

    Each overall carries `seconds` (to midnight, after this month) and `change_seconds`
    (negative: closer to midnight)."""
    by = {}
    for e in entries:
        by.setdefault(e["period"], {})[e["signal"]] = e["status"]
    out, seconds = {}, START_SECONDS
    for p in sorted(by):
        if not all(i in by[p] for i in signal_ids):
            out[p] = None
            continue
        statuses = [by[p][i] for i in signal_ids]
        net = statuses.count("accelerating") - statuses.count("stabilizing")
        after = max(0, seconds - STEP_SECONDS * net)
        out[p] = {**overall_for(statuses), "seconds": after, "change_seconds": after - seconds}
        seconds = after
    return out


def clock_text(seconds):
    """900 -> "15:00": minutes and seconds to midnight."""
    return f"{seconds // 60}:{seconds % 60:02d}"


def newest(history):
    """The top-level `overall`: the newest period's, with its period. None if there is none."""
    if not history:
        return None
    p = max(history)
    return {"period": p, **history[p]} if history[p] else None
