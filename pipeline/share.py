"""The plain-text summary of the newest month, for the site's Share button, the RSS feed and social posts.

Deterministic, from the readings only: no model-written text, so nothing is posted that a model phrased.
"""

from datetime import date

from overall import clock_text

SITE = "https://ai-signals.langd0n.com/"
# A colored square for the glance, plus a symbol that still reads without color.
SYMBOL = {"accelerating": "🟥▲", "stabilizing": "🟩▼", "unclear": "⬜●", "no_change": "⬜="}
NO_READING = "⬜–"


def share_text(entries, signals, overall):
    """signals: [{"id", "name"}] in display order. overall: the top-level `overall` (None if there is none)."""
    if not overall:
        return None
    period = overall["period"]
    status = {e["signal"]: e["status"] for e in entries if e["period"] == period}
    month = date.fromisoformat(period + "-01").strftime("%b %Y")
    lines = [f"AI Singularity Signals · {month}"]
    if "seconds" in overall:
        lines.append(f"🕛 {clock_text(overall['seconds'])} to midnight")
    lines.append(f"{SYMBOL[overall['status']]} Overall: {overall['status']}")
    lines += [f"{SYMBOL.get(status.get(s['id']), NO_READING)} {s['name']}" for s in signals]
    lines.append(SITE)
    return "\n".join(lines)
