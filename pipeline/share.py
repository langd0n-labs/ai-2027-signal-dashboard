"""The plain-text summary of the newest month, for the site's Share button and social posts.

Deterministic, from the readings only: no model-written text, so nothing is posted that a model phrased.
Just the clock: the site, and later its preview image, carry the rest.
"""

from datetime import date

from overall import clock_text

SITE = "https://ai-signals.langd0n.com/"


def share_text(overall):
    """overall: the top-level `overall` (None if there is none)."""
    if not overall:
        return None
    month = date.fromisoformat(overall["period"] + "-01").strftime("%b %Y")
    clock = f"{clock_text(overall['seconds'])} to midnight" if "seconds" in overall else f"Overall: {overall['status']}"
    return "\n".join([f"AI Singularity Signals · {month}", clock, SITE])
