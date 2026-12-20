"""The RSS feed of monthly readings, data/feed.xml, built from data/signals.json.

One item per month with an overall reading, newest first: the share text and the overall
justification, linking to that month's brief. Readings only, no model-written text, so email and
feed readers get the same deterministic summary as the Share button. Deterministic: rebuilding from
the same signals.json gives the same bytes, so check_data.py can compare.

    python pipeline/feed.py      # rewrite data/feed.xml from data/signals.json
"""

import json
from datetime import date, datetime
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

from share import SITE, share_text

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
        text = share_text(entries, signals, {"period": period, **overall})
        stamps = [e["classified_at"] for e in entries if e["period"] == period and e.get("classified_at")]
        link = f"{SITE}brief.html?month={period}"
        body = f"{text}\n\n{overall['justification']}"
        items.append("\n".join([
            "    <item>",
            f"      <title>{escape(f'{month}: {overall['status']}')}</title>",
            f"      <link>{escape(link)}</link>",
            f'      <guid isPermaLink="false">ai-2027-signals-{period}</guid>',
            *([f"      <pubDate>{_rfc822(max(stamps))}</pubDate>"] if stamps else []),
            f"      <description>{escape(escape(body).replace(chr(10), '<br>'))}</description>",  # HTML, so lines survive
            "    </item>",
        ]))
    return "\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "  <channel>",
        "    <title>AI 2027 Signal Dashboard</title>",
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
