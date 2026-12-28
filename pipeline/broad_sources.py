"""Broad sources: general feeds that can inform any signal.

collect_broad(period) fetches each broad source once per period. fetch_sources.collect() adds the same results
to every signal's evidence, under a heading that tells the model to use only the items relevant to that signal.
Only items whose title is about AI are kept (AI_TITLE).

Two kinds:
- Sources that accept past dates (GOV.UK search, Pew Research, World Bank documents) answer for any period,
  so they count in backfills too.
- Feeds that keep only recent items (STORED_FEEDS) cannot answer for a past period. Each run stores their AI
  items in the source cache (source_cache.py), and a period reads its items from that store. Such a feed counts
  only from the month in its config entry ("from"), the first full month after it was added.
"""

import json
import re
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date
from email.utils import parsedate_to_datetime
from functools import lru_cache

import source_cache
from fetch_sources import QUICK, bounds, get, prev_period, safe, unit

# "AI" and "LLM" match in capitals only, so "Ai Weiwei" does not count; the phrases match in any case.
AI_TITLE = re.compile(
    r"\b(AI|LLMs?|OpenAI|Anthropic|DeepMind|(?i:artificial intelligence|machine learning|generative|chatbots?|chatgpt|"
    r"large language models?|frontier models?|deepfakes?))\b|(?<!\w)A\.I\.(?!\w)"
)
ITEMS_LISTED = 8  # per source and period; the model sees at most this many titles from one source
MAX_BROAD_LINKS = ITEMS_LISTED

GOVUK_SKIP_FORMATS = {"person", "organisation", "policy_group", "ministerial_role", "topic", "world_location", "worldwide_organisation"}


def is_ai(title):
    return bool(AI_TITLE.search(title or ""))


def _result(source, header, items, extra=()):
    """Turn dated items into the fetcher result format, newest first."""
    items = sorted(items, key=lambda i: i["date"], reverse=True)[:ITEMS_LISTED]
    lines = [header, *extra] + [f"- {i['date']}: {i['title']}" for i in items]
    links = [{"title": f"{source}: {i['title']}", "url": i["url"]} for i in items]
    return {"source": source, "status": "ok" if items else "empty", "lines": lines, "links": links}


def _https(url):
    return "https://" + url.split("://", 1)[1] if url.startswith("http://") else url


def govuk(period):
    """GOV.UK pages published this period that mention artificial intelligence, across all of government.
    The total count is attention, not an outcome; the titles are the evidence."""
    def search(p, count, fields=""):
        start, end = bounds(p)
        params = {"q": '"artificial intelligence"', "filter_public_timestamp": f"from:{start},to:{end}", "count": count}
        if fields:
            params["fields"] = fields
        return json.loads(get("https://www.gov.uk/api/search.json?" + urllib.parse.urlencode(params), **QUICK))

    now = search(period, 60, "title,link,public_timestamp,format")
    before = search(prev_period(period), 0)
    items = [
        {"date": r["public_timestamp"][:10], "title": r["title"].strip(), "url": "https://www.gov.uk" + r["link"]}
        for r in now.get("results", [])
        if r.get("format") not in GOVUK_SKIP_FORMATS and r.get("link", "").startswith("/") and is_ai(r.get("title"))
    ]
    header = f"GOV.UK (UK government) pages that mention artificial intelligence this {unit(period)}, newest first:"
    extra = [f"{now.get('total', 0)} pages this {unit(period)}, {before.get('total', 0)} the {unit(period)} before (attention, not outcomes)."]
    return _result("GOV.UK", header, items, extra)


PEW_MAX_PAGES = 30


@lru_cache(maxsize=None)
def _pew_page(n):
    return get(f"https://www.pewresearch.org/feed/?paged={n}", **QUICK)


def _rss_items(text):
    """Title, link and date of each item in an RSS or Atom document."""
    root = ET.fromstring(text)
    out = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag not in ("item", "entry"):
            continue
        fields = {c.tag.rsplit("}", 1)[-1]: c for c in el}
        title = (fields["title"].text or "").strip() if "title" in fields else ""
        links = [c for c in el if c.tag.rsplit("}", 1)[-1] == "link"]
        link = next((c for c in links if c.get("rel") in (None, "alternate")), links[0] if links else None)
        url = (link.text or link.get("href") or "").strip() if link is not None else ""
        raw = next((fields[k].text for k in ("pubDate", "published", "updated", "date") if k in fields and fields[k].text), "")
        try:
            day = parsedate_to_datetime(raw.strip()).date()
        except (TypeError, ValueError):
            try:
                day = date.fromisoformat(raw.strip()[:10])
            except ValueError:
                continue
        if title and url:
            out.append({"date": day.isoformat(), "title": " ".join(title.split()), "url": _https(url)})
    return out


def pew(period):
    """Pew Research Center posts this period with an AI title. The feed pages back in time, so past periods work."""
    start, end = bounds(period)
    found = {}
    for n in range(1, PEW_MAX_PAGES + 1):
        try:
            page = _rss_items(_pew_page(n))
        except urllib.error.HTTPError as e:
            if e.code != 404 or n == 1:  # a page past the end of the feed is a 404
                raise
            raise RuntimeError(f"Pew feed ended before {start}") from e
        if not page:
            raise RuntimeError(f"Pew feed ended before {start}")
        # pages shift as posts are added, so an item can appear on two pages (and on two cached pages in a rerun)
        found.update((i["url"], i) for i in page if start.isoformat() <= i["date"] <= end.isoformat() and is_ai(i["title"]))
        if min(i["date"] for i in page) < start.isoformat():
            break
    else:
        raise RuntimeError(f"Pew feed did not reach {start} within {PEW_MAX_PAGES} pages")
    return _result("Pew Research", f"Pew Research Center posts about AI this {unit(period)} (US public opinion research):", list(found.values()))


def worldbank(period):
    """World Bank documents and reports this period with an AI title."""
    start, end = bounds(period)
    params = {"format": "json", "qterm": '"artificial intelligence"', "strdate": start.isoformat(), "enddate": end.isoformat(),
              "rows": 100, "fl": "display_title,docdt,url", "srt": "docdt", "order": "desc"}
    docs = json.loads(get("https://search.worldbank.org/api/v3/wds?" + urllib.parse.urlencode(params), **QUICK)).get("documents", {})
    items = [
        {"date": d["docdt"][:10], "title": " ".join(str(d["display_title"]).split()), "url": _https(d["url"])}
        for k, d in docs.items()
        if k != "facets" and d.get("url") and d.get("docdt") and is_ai(str(d.get("display_title")))
    ]
    return _result("World Bank", f"World Bank documents and reports about AI this {unit(period)}:", items)


# Feeds that keep only recent items: stored between runs, counted from the month in config "from".
STORED_FEEDS = {
    "fed": ("Federal Reserve", "https://www.federalreserve.gov/feeds/speeches.xml", "Federal Reserve speeches about AI"),
    "ecb": ("ECB", "https://www.ecb.europa.eu/rss/press.html", "European Central Bank press items about AI"),
    "eu_digital": ("EU digital strategy", "https://digital-strategy.ec.europa.eu/en/rss.xml", "European Commission digital strategy items about AI"),
}


@lru_cache(maxsize=None)
def refresh_stored(feed_id):
    """Fetch a stored feed once per run and add its AI items to the store. Returns every stored item."""
    _, url, _ = STORED_FEEDS[feed_id]
    fresh = [i for i in _rss_items(get(url, **QUICK)) if is_ai(i["title"])]
    return tuple(source_cache.add_items(feed_id, fresh))


def stored_feed(feed_id, period):
    """A period's items from the store. If the feed cannot be fetched now, the stored items still count;
    the source fails only when the fetch fails and the store has nothing for the period."""
    name, _, label = STORED_FEEDS[feed_id]
    start, end = bounds(period)
    try:
        stored = refresh_stored(feed_id)
    except Exception:  # noqa: BLE001 - fall back to the store; raise below if it has nothing
        stored, fresh = tuple(source_cache.items(feed_id)), False
        print(f"{name}: feed could not be fetched; using stored items")
    else:
        fresh = True
    items = [i for i in stored if start.isoformat() <= i["date"] <= end.isoformat()]
    if not fresh and not items:
        raise RuntimeError(f"{name} could not be fetched and the store has no items for {period}")
    extra = [] if fresh else [f"{name} could not be fetched this run; these are the items stored earlier."]
    return _result(name, f"{label} this {unit(period)}:", items, extra)


DATED = {"govuk": ("GOV.UK", govuk), "pew": ("Pew Research", pew), "worldbank": ("World Bank", worldbank)}


def counts_for(entry, period):
    """A stored feed counts only from its "from" month; a dated source counts for every period."""
    return "from" not in entry or bounds(period)[0].strftime("%Y-%m") >= entry["from"]


@lru_cache(maxsize=None)
def _collect_broad(period, config):
    parts = []
    for entry in (dict(e) for e in config):
        if not counts_for(entry, period):
            continue
        sid = entry["id"]
        if sid in DATED:
            name, fn = DATED[sid]
            parts.append(safe(name, fn, period, max_links=MAX_BROAD_LINKS))
        elif sid in STORED_FEEDS:
            parts.append(safe(STORED_FEEDS[sid][0], stored_feed, sid, period, max_links=MAX_BROAD_LINKS))
        else:
            raise ValueError(f"unknown broad source: {sid}")
    for part in parts:
        part["broad"] = True
    return tuple(parts)


def refresh_all(config):
    """Store the current items of every stored feed, including feeds that do not count yet, so their first
    counted month is complete. A failure here is reported when a period reads the feed."""
    for entry in config:
        if entry["id"] in STORED_FEEDS:
            try:
                refresh_stored(entry["id"])
            except Exception:  # noqa: BLE001 - one feed failing must not stop the run
                pass


def collect_broad(period, config):
    """The broad sources' results for a period, fetched once per period and run. config is the [[broad]] list."""
    refresh_all(config)
    key = tuple(tuple(sorted(e.items())) for e in config)
    return [dict(p, links=list(p["links"]), lines=list(p["lines"])) for p in _collect_broad(period, key)]
