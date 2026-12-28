"""The RSS feed of monthly readings, data/feed.xml, built from data/signals.json.

One item per month with an overall reading, newest first: the month's clock picture if data/clock/ has
one, the clock and the AI 2027 pace, the month's move, the first paragraph of that month's brief (or, without a brief, the overall reading and its count),
and each signal's reading, linking to the brief. It carries more than the Share button's text. The brief
paragraph is the only model-written text. Deterministic: rebuilding from the same signals.json and
data/briefs/ and data/clock/ gives the same bytes, so check_data.py can compare. briefs.py rebuilds it after
writing a brief; the monthly workflow rebuilds it after clock_image.js writes the picture.

    python pipeline/feed.py      # rewrite data/feed.xml from data/signals.json
"""

import json
import re
from datetime import date, datetime
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

from overall import clock_text, move_text, pace_seconds
from share import SITE

WORDS = {"accelerating": "accelerating", "slowing": "slowing", "unclear": "unclear", "no_change": "no change"}


def brief_paragraph(period, briefs_dir):
    """The month paragraph of data/briefs/<period>.json, or None if there is none."""
    try:
        text = json.loads((briefs_dir / f"{period}.json").read_text())["monthly"]["month_paragraph"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(text, str):
        return None
    # Model-written: drop characters XML 1.0 does not allow, which escaping does not remove.
    text = re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text).strip()
    return text or None


def item_html(period, overall, entries, signals, paragraph=None, image=False):
    """The item body as HTML: paragraphs and a list, every value escaped. `image`: the month has a clock picture."""
    month = date.fromisoformat(period + "-01").strftime("%B %Y")
    status = {e["signal"]: e["status"] for e in entries if e["period"] == period}
    paras = []
    if image:
        alt = f"The clock for {month}" + (f": {clock_text(overall['seconds'])} to midnight" if "seconds" in overall else "")
        attr = lambda v: escape(v, {'"': "&quot;"})
        paras.append(f'<img src="{attr(image_url(period))}" alt="{attr(alt)}" width="1200" height="630">')
    if "seconds" in overall:
        paras.append(f"{clock_text(overall['seconds'])} to midnight. AI 2027 pace: {clock_text(pace_seconds(period))}.<br>"
                     f"{escape(move_text(overall.get('change_seconds', 0)))}.")
    # The brief's paragraph states the overall reading and its count; without a brief, state them here.
    paras.append(escape(paragraph) if paragraph else f"Overall: {escape(WORDS[overall['status']])}. {escape(overall['justification'])}")
    rows = "".join(f"<li>{escape(s['name'])}: {escape(WORDS.get(status.get(s['id']), 'no reading'))}</li>" for s in signals)
    link = f"{SITE}brief.html?month={period}"
    return "".join([*(f"<p>{p}</p>" for p in paras), f"<ul>{rows}</ul>",
                    f'<p><a href="{escape(link)}">Read the {month} brief</a></p>'])

def image_url(period):
    """Where the site publishes data/clock/clock-<period>.png (pipeline/clock_image.js)."""
    return f"{SITE}data/clock/clock-{period}.png"


ROOT = Path(__file__).resolve().parent.parent
FEED = ROOT / "data" / "feed.xml"
MAX_ITEMS = 24


def _rfc822(iso):
    return format_datetime(datetime.fromisoformat(iso.replace("Z", "+00:00")))


def build_feed(doc, briefs_dir=None, clock_dir=None):
    briefs_dir = briefs_dir or ROOT / "data" / "briefs"
    clock_dir = clock_dir or ROOT / "data" / "clock"
    entries, signals = doc.get("entries", []), doc.get("signals", [])
    items = []
    for period, overall in sorted((doc.get("overall_by_period") or {}).items(), reverse=True)[:MAX_ITEMS]:
        if not overall:
            continue
        month = date.fromisoformat(period + "-01").strftime("%B %Y")
        title = f"{month}: {clock_text(overall['seconds'])} to midnight" if "seconds" in overall else f"{month}: {overall['status']}"
        stamps = [e["classified_at"] for e in entries if e["period"] == period and e.get("classified_at")]
        link = f"{SITE}brief.html?month={period}"
        items.append("\n".join([
            "    <item>",
            f"      <title>{escape(title)}</title>",
            f"      <link>{escape(link)}</link>",
            f'      <guid isPermaLink="false">ai-2027-signals-{period}</guid>',
            *([f"      <pubDate>{_rfc822(max(stamps))}</pubDate>"] if stamps else []),
            f"      <description>{escape(item_html(period, overall, entries, signals, brief_paragraph(period, briefs_dir),
                                                               (clock_dir / f"clock-{period}.png").is_file()))}</description>",  # HTML, escaped once more for XML
            "    </item>",
        ]))
    return "\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "  <channel>",
        "    <title>AI Singularity Signals</title>",
        f"    <link>{SITE}</link>",
        f'    <atom:link href="{SITE}feed.xml" rel="self" type="application/rss+xml"/>',
        "    <description>Monthly readings of five signals tracked against the AI 2027 scenario.</description>",
        "    <language>en</language>",
        *items,
        "  </channel>",
        "</rss>",
        "",
    ])


def write(doc, path=FEED):
    path.write_text(build_feed(doc, path.parent / "briefs", path.parent / "clock"))


if __name__ == "__main__":
    write(json.loads((ROOT / "data" / "signals.json").read_text()))
