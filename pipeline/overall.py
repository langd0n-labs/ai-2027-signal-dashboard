"""The overall reading: the "margin of 2" rule. Deterministic, no model call.

Per month, count accelerating (a) and slowing (s) among the signals. Overall is accelerating
if a - s >= 2, slowing if s - a >= 2, otherwise unclear. Unclear and no_change count for neither side.
A month with fewer readings than signals has no overall (None); a no_change entry is a reading.

The clock is cumulative: it shows where we are, not this month's direction. It starts at START_SECONDS
to midnight before the first month. Each complete month moves it STEP_SECONDS closer for every signal
accelerating and STEP_SECONDS back for every signal slowing; unclear and no_change do not move it.
It stops at midnight (0). A month without an overall reading does not move it.
"""

MARGIN = 2
# Calibrated to the scenario (#74): if every month from April 2025 read accelerating by the overall margin
# (net MARGIN signals), the clock would reach midnight after 32 readings, at the end of 2027, the scenario's
# superintelligence point. 900 / (32 * 2) = 14.06, rounded to 14. The clock keeps running after 2027.
START_SECONDS = 15 * 60
STEP_SECONDS = 14
START_PERIOD = "2025-04"  # the first month; the clock reads START_SECONDS before it


def overall_for(statuses):
    """statuses: one status per signal. Returns {"status", "justification"}."""
    n = {s: statuses.count(s) for s in ("accelerating", "slowing", "unclear", "no_change")}
    diff = n["accelerating"] - n["slowing"]
    counts = f"{n['accelerating']} accelerating, {n['slowing']} slowing, {n['unclear']} unclear"
    if n["no_change"]:
        counts += f", {n['no_change']} no change"  # counts for neither side, like unclear
    if abs(diff) >= MARGIN:
        status = "accelerating" if diff > 0 else "slowing"
        return {"status": status, "justification": f"{counts}: {status} leads by {abs(diff)}."}
    if diff == 0:
        why = f"accelerating and slowing are level; a lead of {MARGIN} is needed."
    else:
        why = f"{'accelerating' if diff > 0 else 'slowing'} leads by 1, short of the {MARGIN} needed."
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
        net = statuses.count("accelerating") - statuses.count("slowing")
        after = max(0, seconds - STEP_SECONDS * net)
        out[p] = {**overall_for(statuses), "seconds": after, "change_seconds": after - seconds}
        seconds = after
    return out


def pace_seconds(period):
    """Where the scenario's pace (a net MARGIN signals accelerating every month) puts the clock after `period`:
    the dotted hand on the site. "2026-11" -> 340."""
    y, m = map(int, period.split("-"))
    sy, sm = map(int, START_PERIOD.split("-"))
    months = max(0, (y - sy) * 12 + m - sm + 1)
    return max(0, START_SECONDS - MARGIN * STEP_SECONDS * months)


def move_text(change_seconds):
    """A month's move in words: -14 -> "14 seconds closer this month", 0 -> "No move this month"."""
    if not change_seconds:
        return "No move this month"
    m, s = divmod(abs(change_seconds), 60)
    words = " ".join(w for w in (m and f"{m} minute{'s' if m > 1 else ''}", s and f"{s} second{'s' if s > 1 else ''}") if w)
    return f"{words} {'closer' if change_seconds < 0 else 'further'} this month"


def clock_text(seconds):
    """Minutes and seconds to midnight: 396 -> "6m 36s", 900 -> "15m", 14 -> "14s", 0 -> "0s".
    Not "6:36", which reads as a time of day."""
    m, s = divmod(seconds, 60)
    return " ".join(part for part in (m and f"{m}m", s and f"{s}s") if part) or "0s"


def newest(history):
    """The top-level `overall`: the newest period's, with its period. None if there is none."""
    if not history:
        return None
    p = max(history)
    return {"period": p, **history[p]} if history[p] else None
