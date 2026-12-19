"""The overall reading: the "margin of 2" rule. Deterministic, no model call.

Per month, count accelerating (a) and stabilizing (s) among the signals. Overall is accelerating
if a - s >= 2, stabilizing if s - a >= 2, otherwise unclear. Unclear and no_change count for neither side.
A month with fewer readings than signals has no overall (None); a no_change entry is a reading.
"""

MARGIN = 2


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
    """{period: overall or None} for every period in entries, oldest first."""
    by = {}
    for e in entries:
        by.setdefault(e["period"], {})[e["signal"]] = e["status"]
    return {
        p: overall_for([by[p][i] for i in signal_ids]) if all(i in by[p] for i in signal_ids) else None
        for p in sorted(by)
    }


def newest(history):
    """The top-level `overall`: the newest period's, with its period. None if there is none."""
    if not history:
        return None
    p = max(history)
    return {"period": p, **history[p]} if history[p] else None
