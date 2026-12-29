"""The plain-text summary of the newest month, for the site's Share button and social posts.

Deterministic, from the readings only: no model-written text, so nothing is posted that a model phrased.
Just the clock: the site, and its preview image, carry the rest.

The link carries the month (`?m=YYYY-MM`). Link previews are cached per exact address (Telegram keeps
a stored "no preview" for the bare address), so a new address each month gets a fresh preview with
that month's clock. The site ignores the query.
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
    return "\n".join([f"AI Singularity Signals · {month}", clock, f"{SITE}?m={overall['period']}"])
