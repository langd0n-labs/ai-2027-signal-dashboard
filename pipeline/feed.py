"""The RSS feed of monthly readings, data/feed.xml, built from data/signals.json.

One item per month with an overall reading, newest first: the clock and the AI 2027 pace, the month's
move, the overall reading with its count, and each signal's reading, linking to that month's brief. It
carries more than the Share button's text. Readings only, no model-written text. Deterministic: rebuilding from
the same signals.json gives the same bytes, so check_data.py can compare.

    python pipeline/feed.py      # rewrite data/feed.xml from data/signals.json
"""

import json
from datetime import date, datetime
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

from overall import clock_text, move_text, pace_seconds
from share import SITE

WORDS = {"accelerating": "accelerating", "slowing": "slowing", "unclear": "unclear", "no_change": "no change"}


def item_html(period, overall, entries, signals):
    """The item body as HTML: paragraphs and a list, every value escaped."""
    month = date.fromisoformat(period + "-01").strftime("%B %Y")
    status = {e["signal"]: e["status"] for e in entries if e["period"] == period}
    paras = []
    if "seconds" in overall:
        paras.append(f"{clock_text(overall['seconds'])} to midnight. AI 2027 pace: {clock_text(pace_seconds(period))}.<br>"
                     f"{escape(move_text(overall.get('change_seconds', 0)))}.")
    paras.append(f"Overall: {escape(WORDS[overall['status']])}. {escape(overall['justification'])}")
    rows = "".join(f"<li>{escape(s['name'])}: {escape(WORDS.get(status.get(s['id']), 'no reading'))}</li>" for s in signals)
    link = f"{SITE}brief.html?month={period}"
    return "".join([*(f"<p>{p}</p>" for p in paras), f"<ul>{rows}</ul>",
                    f'<p><a href="{escape(link)}">Read the {month} brief</a></p>'])

ROOT = Path(__file__).resolve().parent.parent
FEED = ROOT / "data" / "feed.xml"
MAX_ITEMS = 24


def _rfc822(iso):
    return format_datetime(datetime.fromisoformat(iso.replace("Z", "+00:00")))


def build_feed(doc):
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
            f"      <description>{escape(item_html(period, overall, entries, signals))}</description>",  # HTML, escaped once more for XML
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
    path.write_text(build_feed(doc))


if __name__ == "__main__":
    write(json.loads((ROOT / "data" / "signals.json").read_text()))
