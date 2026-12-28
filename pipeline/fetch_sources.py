"""Collect evidence for one signal and one period from public sources that accept past dates.

A period is a calendar month ("2026-09") for the monthly readings or an ISO week ("2026-W43",
Monday to Sunday) for the weekly developments.

Every fetcher returns a dict: {"source", "status", "lines", "links"}.
- "status" is "ok" (found something), "empty" (worked, found nothing) or "failed" (could not fetch).
- "lines" is plain text for the model.
- "links" is [{"title", "url"}] shown on the site. Links only ever point at the sources' own pages
  (ALLOWED_HOSTS), never at a URL a third party submitted.
A failed source returns "failed" instead of raising, so one outage does not stop the run.
"""

import calendar
import csv
import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from functools import lru_cache

import source_cache

USER_AGENT = "ai-2027-signal-dashboard (+https://github.com/langd0n-labs/ai-2027-signal-dashboard)"
ALLOWED_HOSTS = {
    "www.federalregister.gov", "fred.stlouisfed.org", "arxiv.org", "epoch.ai",
    "news.ycombinator.com", "huggingface.co", "en.wikipedia.org",
    "blog.gdeltproject.org",  # GDELT is no longer fetched (#78); older readings still link to it
    # broad sources (broad_sources.py)
    "www.gov.uk", "www.pewresearch.org", "documents.worldbank.org", "www.federalreserve.gov", "www.ecb.europa.eu",
    "digital-strategy.ec.europa.eu",
    # labor series: Indeed Hiring Lab (its data repository), Eurostat, ILOSTAT
    "github.com", "ec.europa.eu", "ilostat.ilo.org",
}
# Hosts that serve many owners: a link must also start with the source's own path. Broad-source feeds can carry
# any URL, so github.com without a path would let a feed item link to any repository.
ALLOWED_PATHS = {"github.com": ("/hiring-lab/job_postings_tracker",), "ec.europa.eu": ("/eurostat/",)}


def month_bounds(period):
    """'2026-04' -> (date(2026, 4, 1), date(2026, 4, 30))."""
    year, month = map(int, period.split("-"))
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def prev_month(period):
    year, month = map(int, period.split("-"))
    return f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"


def is_week(period):
    return "-W" in period


def bounds(period):
    """First and last day of a month or an ISO week: '2026-W43' -> (date(2026, 10, 19), date(2026, 10, 25))."""
    if not is_week(period):
        return month_bounds(period)
    year, week = map(int, period.split("-W"))
    start = date.fromisocalendar(year, week, 1)
    return start, start + timedelta(days=6)


def prev_period(period):
    if not is_week(period):
        return prev_month(period)
    year, week, _ = (bounds(period)[0] - timedelta(days=7)).isocalendar()
    return f"{year}-W{week:02d}"


def unit(period):
    return "week" if is_week(period) else "month"


def get(url, retries=4, wait=10, timeout=90):
    """GET with backoff on 429 and 5xx. Every response is stored in the source cache when it is on,
    and a rerun that reuses the cache answers from it (source_cache.py)."""
    stored = source_cache.load(url)
    if stored is not None:
        return stored
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8-sig")
            source_cache.save(url, body)
            return body
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500 or attempt == retries - 1:
                raise
        except urllib.error.URLError:
            if attempt == retries - 1:
                raise
        time.sleep(wait * 2**attempt)


# The newer sources are fast and reliable, so a failure should not stall a run for minutes.
QUICK = {"retries": 2, "wait": 5, "timeout": 30}
MAX_LINKS_PER_SOURCE = 2  # so one source cannot crowd the others out of run.py's link cap


def result(source, lines, links, found):
    return {"source": source, "status": "ok" if found else "empty", "lines": lines, "links": links}


def allowed_url(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        return False
    return parts.path.startswith(ALLOWED_PATHS.get(parts.hostname, ("",)))


def allowed(link):
    return allowed_url(link["url"])


def safe(source, fn, *args, max_links=MAX_LINKS_PER_SOURCE):
    try:
        out = fn(*args)
    except Exception as e:  # noqa: BLE001 - one source failing must not stop the others
        return {"source": source, "status": "failed", "lines": [f"{source}: unavailable for this period ({type(e).__name__})."], "links": []}
    out["links"] = [link for link in out["links"] if allowed(link)][:max_links]
    return out


@lru_cache(maxsize=None)
def _fred_rows(sid):
    return list(csv.reader(io.StringIO(get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"))))[1:]


def fred(series, period):
    """Last 13 observations on or before the end of the month, so the model sees the trend."""
    _, end = bounds(period)
    sid = series["id"]
    obs = [(d, v) for d, v in _fred_rows(sid) if d <= end.isoformat() and v not in ("", ".")][-13:]
    if not obs:
        return result("FRED", [f"FRED {sid}: no observations by {end}."], [], False)
    series_text = ", ".join(f"{d}: {v}" for d, v in obs)
    url = f"https://fred.stlouisfed.org/series/{sid}"
    return result("FRED", [f"FRED {sid}, {series['name']}. Observations by date: {series_text}"],
                  [{"title": f"FRED: {series['name']}", "url": url}], True)


def _months_text(obs):
    return ", ".join(f"{m}: {v:g}" for m, v in obs)


INDEED = "https://raw.githubusercontent.com/hiring-lab/job_postings_tracker/master"


def _indeed_file(country, by_sector):
    """Daily 'total postings' index values from one Indeed Hiring Lab file, by sector ("" for the whole country).
    A failed download is remembered for the run, so the other entries that read the same file fail at once."""
    out = _indeed_download(country, by_sector)
    if isinstance(out, Exception):
        raise out
    return out


@lru_cache(maxsize=None)
def _indeed_download(country, by_sector):
    try:
        return _indeed_parse(country, by_sector)
    except Exception as e:  # noqa: BLE001 - re-raised by _indeed_file for every entry
        return e


def _indeed_parse(country, by_sector):
    if by_sector:
        url, column = f"{INDEED}/{country}/job_postings_by_sector_{country}.csv", "indeed_job_postings_index"
    else:
        url, column = f"{INDEED}/{country}/aggregate_job_postings_{country}.csv", "indeed_job_postings_index_SA"
    out = {}
    for row in csv.DictReader(io.StringIO(get(url, **QUICK))):
        if row["variable"] == "total postings" and row[column]:
            out.setdefault(row.get("display_name", "") if by_sector else "", []).append((row["date"], float(row[column])))
    return out


def indeed(series, period):
    """Monthly averages of Indeed's daily job postings index, for the 13 months up to the end of the period.
    The data are updated weekly and lag about three weeks, so the latest month can be partial; it is marked."""
    _, end = bounds(period)
    country, sector = series["country"], series.get("sector", "")
    daily = [(d, v) for d, v in _indeed_file(country, bool(sector)).get(sector, []) if d <= end.isoformat()]
    label = f"{country}, {sector or 'all job postings'}"
    if not daily:
        return result("Indeed Hiring Lab", [f"Indeed Hiring Lab {label}: no data by {end}."], [], False)
    months = {}
    for d, v in daily:
        months.setdefault(d[:7], []).append(v)
    obs = [(m, round(sum(vs) / len(vs), 1)) for m, vs in sorted(months.items())][-13:]
    last = daily[-1][0]
    if last[:7] < f"{end:%Y-%m}":
        note = f" (no data yet for {end:%Y-%m}; the data run through {last})"
    elif last < month_bounds(last[:7])[1].isoformat():
        note = f" (the last month runs only through {last})"
    else:
        note = ""
    line = (f"Indeed Hiring Lab job postings index, {label} (seasonally adjusted, 1 February 2020 = 100). "
            f"Monthly averages: {_months_text(obs)}{note}")
    return result("Indeed Hiring Lab", [line],
                  [{"title": "Indeed Hiring Lab: job postings tracker", "url": "https://github.com/hiring-lab/job_postings_tracker"}], True)


@lru_cache(maxsize=None)
def _eurostat_rows(dataset, filters):
    """One monthly Eurostat series from 2019: the filters must pick exactly one value of every other dimension."""
    params = {"format": "JSON", "lang": "EN", "sinceTimePeriod": "2019-01", **dict(filters)}
    url = f"https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{dataset}?" + urllib.parse.urlencode(params)
    data = json.loads(get(url, **QUICK))
    if any(size != 1 for dim, size in zip(data["id"], data["size"]) if dim != "time"):
        raise ValueError(f"Eurostat {dataset}: the filters match more than one series")
    index, values = data["dimension"]["time"]["category"]["index"], data["value"]
    if isinstance(values, list):  # JSON-stat may send dense data as a list, with null for a missing value
        values = {str(i): v for i, v in enumerate(values) if v is not None}
    return tuple(sorted((month, values[str(i)]) for month, i in index.items() if str(i) in values))


def eurostat(series, period):
    """Last 13 monthly observations of a Eurostat series up to the end of the period."""
    _, end = bounds(period)
    dataset = series["dataset"]
    filters = tuple(sorted(series["filters"].items()))
    obs = [(m, v) for m, v in _eurostat_rows(dataset, filters) if m <= f"{end:%Y-%m}"][-13:]
    if not obs:
        return result("Eurostat", [f"Eurostat {dataset}: no observations by {end:%Y-%m}."], [], False)
    return result("Eurostat", [f"Eurostat, {series['name']}. Observations by month: {_months_text(obs)}"],
                  [{"title": f"Eurostat: {series['name']}",
                    "url": f"https://ec.europa.eu/eurostat/databrowser/view/{dataset}/default/table"}], True)


ILO_YOUTH = {"id": "UNE_DEA1_SEX_AGE_RT_M", "sex": "SEX_T", "classif1": "AGE_YTHADULT_Y15-24"}


@lru_cache(maxsize=None)
def _ilo_youth_rows(countries):
    """From 2024 only: the earliest month any reading uses is April 2024 (13 months before April 2025), and ILO data
    published before 3 May 2023 is not under CC BY 4.0."""
    params = {**ILO_YOUTH, "ref_area": "+".join(countries), "timefrom": "2024M01", "format": ".csv"}
    rows = {}
    for row in csv.DictReader(io.StringIO(get("https://rplumber.ilo.org/data/indicator/?" + urllib.parse.urlencode(params), **QUICK))):
        if row["obs_value"]:
            rows.setdefault(row["ref_area"], []).append((row["time"].replace("M", "-"), round(float(row["obs_value"]), 1)))
    return {country: sorted(obs) for country, obs in rows.items()}


def ilostat_youth(countries, period):
    """ILOSTAT youth (15-24) unemployment rate, seasonally adjusted, for countries outside the EU and the US:
    the last 13 monthly observations up to the end of the period, one line per country."""
    _, end = bounds(period)
    rows = _ilo_youth_rows(tuple(c["country"] for c in countries))
    lines = []
    for c in countries:
        obs = [(m, v) for m, v in rows.get(c["country"], []) if m <= f"{end:%Y-%m}"][-13:]
        lines.append(f"ILOSTAT youth unemployment rate (15-24, %, seasonally adjusted), {c['name']}: "
                     + (_months_text(obs) if obs else f"no observations by {end:%Y-%m}."))
    found = any(rows.get(c["country"]) for c in countries)
    return result("ILOSTAT", lines, [{"title": "ILOSTAT: unemployment rate by sex and age, monthly", "url": "https://ilostat.ilo.org/data/"}], found)


FR_TYPES = {"PRESDOCU": "presidential documents", "RULE": "final rules", "PRORULE": "proposed rules", "NOTICE": "notices"}
FR_LISTED = 5  # titles listed per type this month; notices are counted but not listed


def federal_register(term, period):
    """Federal Register documents matching the term by document type, this period vs the one before (month or ISO week).

    Presidential documents, final rules and proposed rules are listed by title and agency. Notices
    are only counted: there are too many and they are mostly routine.
    """

    def query(p, doc_type, per_page):
        start, end = bounds(p)
        params = {
            "conditions[term]": term,
            "conditions[type][]": doc_type,
            "conditions[publication_date][gte]": start.isoformat(),
            "conditions[publication_date][lte]": end.isoformat(),
            "order": "relevance",
            "per_page": per_page,
            "fields[]": ["title", "html_url", "agencies"],
        }
        return json.loads(get("https://www.federalregister.gov/api/v1/documents.json?" + urllib.parse.urlencode(params, doseq=True), **QUICK))

    def attempt(p, t, per_page):
        """One type failing must not lose the others; None means unavailable."""
        try:
            return query(p, t, per_page)
        except Exception:  # noqa: BLE001
            return None

    now = {t: attempt(period, t, FR_LISTED if t != "NOTICE" else 1) for t in FR_TYPES}
    before = {t: attempt(prev_period(period), t, 1) for t in FR_TYPES}
    if all(r is None for r in now.values()):
        raise RuntimeError("Federal Register unavailable")
    n = lambda r: "n/a" if r is None else r.get("count", 0)  # noqa: E731
    counts = ", ".join(f"{name} {n(now[t])} (was {n(before[t])})" for t, name in FR_TYPES.items())
    total = sum(r.get("count", 0) for r in now.values() if r)
    lines = [f"Federal Register documents matching {term} this {unit(period)} (the {unit(period)} before in brackets), by type: {counts}. Total {total}."]
    links = []
    for t, name in FR_TYPES.items():
        docs = (now[t] or {}).get("results", []) if t != "NOTICE" else []
        if docs:
            lines.append(f"Federal Register {name} this {unit(period)}:")
        for d in docs:
            lines.append(f"- {d['title']} ({', '.join(a.get('name', '') for a in d.get('agencies') or [])})")
            links.append({"title": d["title"], "url": d["html_url"]})
    return result("Federal Register", lines, links[:3], total > 0)


HN_MIN_POINTS = 20


def hn(query, period):
    """The most relevant Hacker News stories for the query this month with at least HN_MIN_POINTS points.

    Headlines only: Algolia's per-month story totals swing by an order of magnitude between months
    (368,063 stories indexed for March 2026, 29,607 for April), so counts are not comparable.
    Links go to the HN discussion page, never to the URL the submitter posted.
    """
    start, end = bounds(period)
    lo = calendar.timegm(start.timetuple())
    hi = calendar.timegm(end.timetuple()) + 86400
    params = {"query": query, "tags": "story", "hitsPerPage": 6, "numericFilters": f"created_at_i>={lo},created_at_i<{hi},points>={HN_MIN_POINTS}"}
    hits = json.loads(get("https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(params))).get("hits", [])
    hits.sort(key=lambda h: h.get("points") or 0, reverse=True)
    lines = [f"Relevant Hacker News stories matching '{query}' this {unit(period)}, {HN_MIN_POINTS}+ points (headlines, not a measure of volume):"]
    links = []
    for h in hits:
        url = f"https://news.ycombinator.com/item?id={h['objectID']}"
        lines.append(f"- {h.get('title')} ({h.get('points') or 0} points, {h.get('created_at', '')[:10]})")
        links.append({"title": h.get("title") or url, "url": url})
    return result("Hacker News", lines, links[:2], bool(hits))


def arxiv(query, period):
    """Number of new arXiv submissions in the category this month vs last month."""

    def total(p):
        start, end = bounds(p)
        q = f"{query} AND submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359]"
        # max_results=0 makes arXiv return HTTP 500, so ask for one result and read only the total.
        xml = get("https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"search_query": q, "max_results": 1}))
        node = ET.fromstring(xml).find("{http://a9.com/-/spec/opensearch/1.1/}totalResults")
        time.sleep(3)  # arXiv asks for 3 seconds between API calls
        return int(node.text)

    now, before = total(period), total(prev_period(period))
    category = query.removeprefix("cat:")
    listing = f"{bounds(period)[1]:%Y-%m}"  # arXiv lists by month; a week links to the month it ends in
    return result("arXiv", [f"arXiv submissions in {query}: {now} this {unit(period)}, {before} the {unit(period)} before."],
                  [{"title": f"arXiv listing: {category}, {listing}", "url": f"https://arxiv.org/list/{category}/{listing}"}], now > 0)


@lru_cache(maxsize=1)
def _epoch_rows():
    return list(csv.DictReader(io.StringIO(get("https://epoch.ai/data/notable_ai_models.csv"))))


def _published_in(row, start, end):
    return start.isoformat() <= (row.get("Publication date") or "")[:10] <= end.isoformat()


def epoch_models(period):
    """Notable AI models Epoch AI records as published this month, with training compute where known."""
    start, end = bounds(period)
    pstart, pend = bounds(prev_period(period))
    rows = _epoch_rows()
    now = [r for r in rows if _published_in(r, start, end)]
    before = sum(_published_in(r, pstart, pend) for r in rows)
    lines = [f"Epoch AI notable models published: {len(now)} this {unit(period)}, {before} the {unit(period)} before."]
    for r in now[:12]:
        compute = r.get("Training compute (FLOP)") or "unknown"
        lines.append(f"- {r['Model']} ({r.get('Organization', '')}), training compute {compute} FLOP")
    links = [{"title": "Epoch AI: Notable AI Models dataset (CC BY 4.0)", "url": "https://epoch.ai/data/notable-ai-models"}]
    return result("Epoch AI", lines, links, bool(now))


def _arena_row(rows, day):
    """The best-rated rank-1 row for a publish date."""
    return max((r for r in rows if r["leaderboard_publish_date"][:10] == day), key=lambda r: r["rating"])


def _arena_text(r, day):
    return f"{r['model_name']} ({r['organization']}) rated {r['rating']:.1f} on {day}"


ARENA_MAX_PAGES = 10


def lmarena(config, period):
    """Who held #1 on the LMArena overall leaderboard at the end of this month and last month, and every change of #1.

    Arena ratings are relative to the models compared that month, so a change of #1 matters more
    than a small rating move. Data: Hugging Face datasets-server, lmarena-ai/leaderboard-dataset (CC BY 4.0).
    """
    start, end = month_bounds(prev_month(period))[0], month_bounds(period)[1]
    where = f"\"category\"='overall' AND \"rank\"=1 AND \"leaderboard_publish_date\">='{start}' AND \"leaderboard_publish_date\"<='{end}'"
    rows = []
    for page in range(ARENA_MAX_PAGES):
        params = {"dataset": "lmarena-ai/leaderboard-dataset", "config": config, "split": "full", "where": where,
                  "offset": len(rows), "length": 100}
        data = json.loads(get("https://datasets-server.huggingface.co/filter?" + urllib.parse.urlencode(params), **QUICK))
        rows += [r["row"] for r in data["rows"]]
        if len(rows) >= data["num_rows_total"] or not data["rows"]:
            break
    else:
        raise RuntimeError("LMArena: more rows than ARENA_MAX_PAGES pages")
    label = {"text": "text", "webdev": "WebDev (agentic coding)"}.get(config, config)
    days = sorted({r["leaderboard_publish_date"][:10] for r in rows})
    this_days = [d for d in days if d[:7] == period]
    last_days = [d for d in days if d[:7] == prev_month(period)]
    lines = [f"LMArena {label} leaderboard, overall category, rank 1. Arena ratings are relative, so #1 changing hands matters more than small rating moves."]
    lines.append("End of this month: " + (_arena_text(_arena_row(rows, this_days[-1]), this_days[-1]) if this_days else "no leaderboard published this month") + ".")
    lines.append("End of last month: " + (_arena_text(_arena_row(rows, last_days[-1]), last_days[-1]) if last_days else "no leaderboard published last month") + ".")
    holder = _arena_row(rows, last_days[-1])["model_name"] if last_days else None
    changes = []
    for d in this_days:
        r = _arena_row(rows, d)
        if not last_days and d == this_days[0]:
            holder = r["model_name"]  # no baseline, so the first entry is not a change
        if r["model_name"] != holder:
            changes.append(f"- {d}: {r['model_name']} ({r['organization']}) took #1, rated {r['rating']:.1f}")
            holder = r["model_name"]
    if not last_days:
        lines.append("No leaderboard last month, so changes of #1 cannot be judged.")
    lines.append(f"Changes of #1 during this month: {len(changes)}." if changes else "No change of #1 during this month.")
    lines += changes
    return result("LMArena", lines, [{"title": "LMArena leaderboard dataset (CC BY 4.0)", "url": "https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset"}], bool(this_days))


@lru_cache(maxsize=1)
def _research_use_rows():
    return list(csv.DictReader(io.StringIO(get("https://epoch.ai/data/ai_research_use_monthly.csv", **QUICK))))


def epoch_research_use(period):
    """Share of examined papers that acknowledge AI use, this month vs last month, per preprint server.

    Only field-level rows (empty subfield) are summed; subfield rows are already inside them.
    """
    rows = [r for r in _research_use_rows() if not r["subfield"] and r["examined"] and r["acknowledged"]]

    def share(source, p):
        sel = [r for r in rows if r["source"] == source and r["period"] == p]
        examined = sum(int(r["examined"]) for r in sel)
        return f"{100 * sum(int(r['acknowledged']) for r in sel) / examined:.1f}% of {examined} papers" if examined else "no data"

    sources = sorted({r["source"] for r in rows})
    lines = [f"Epoch AI: share of papers acknowledging AI use, {period} vs {prev_month(period)}:"]
    lines += [f"- {s}: {share(s, period)} this month, {share(s, prev_month(period))} the month before." for s in sources]
    found = any(r["period"] == period for r in rows)
    return result("Epoch AI", lines, [{"title": "Epoch AI: AI use in research (CC BY 4.0)", "url": "https://epoch.ai/data/ai-research-use"}], found)


def wikipedia(article, period):
    """Monthly pageviews (all-access, users) of an English Wikipedia article: this month, last month, same month a year earlier."""
    year, month = map(int, period.split("-"))
    start = month_bounds(f"{year - 1}-{month:02d}")[0]
    end = month_bounds(period)[1]
    url = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/"
           f"{urllib.parse.quote(article, safe='')}/monthly/{start:%Y%m%d}/{end:%Y%m%d}")
    views = {i["timestamp"][:6]: i["views"] for i in json.loads(get(url, **QUICK)).get("items", [])}

    def v(p):
        n = views.get(p.replace("-", ""))
        return "n/a" if n is None else f"{n:,}"

    lines = [f"Wikipedia pageviews of '{article.replace('_', ' ')}': {v(period)} this month, {v(prev_month(period))} last month, {v(f'{year - 1}-{month:02d}')} in the same month a year earlier."]
    return result("Wikipedia", lines, [{"title": f"Wikipedia: {article.replace('_', ' ')}", "url": f"https://en.wikipedia.org/wiki/{urllib.parse.quote(article)}"}], period.replace("-", "") in views)


BROAD_HEADING = ("Broad sources. They are shared by all five signals, so most items will not matter for this one. "
                 "Use only the items that bear on this signal as defined:")


def evidence_lines(evidence):
    """The evidence text for a prompt: the signal's own sources, then the broad sources under their heading."""
    own = [line for part in evidence if not part.get("broad") for line in part["lines"]]
    broad = [line for part in evidence if part.get("broad") for line in part["lines"]]
    return own + (["", BROAD_HEADING, *broad] if broad else [])


def own_sources(evidence):
    """The parts from the signal's own sources: a reading needs at least one of them to have worked."""
    return [part for part in evidence if not part.get("broad")]


def collect(signal, period, broad=()):
    """All evidence for one signal and period, in the order the config lists the sources, then the broad sources
    (the config's [[broad]] list; see broad_sources.py).

    A week skips FRED, Indeed Hiring Lab, Eurostat, ILOSTAT, Epoch AI, LMArena and Wikipedia (monthly data only): their monthly and quarterly series, and Epoch's curation lag, would
    repeat last month's observations as if they were new this week. They stay monthly-only.
    """
    weekly = is_week(period)
    parts = []
    if "federal_register" in signal:
        parts.append(safe("Federal Register", federal_register, signal["federal_register"], period))
    for series in [] if weekly else signal.get("fred", []):
        parts.append(safe("FRED", fred, series, period))
    for series in [] if weekly else signal.get("indeed", []):
        parts.append(safe("Indeed Hiring Lab", indeed, series, period))
    for series in [] if weekly else signal.get("eurostat", []):
        parts.append(safe("Eurostat", eurostat, series, period))
    if signal.get("ilostat_youth") and not weekly:
        parts.append(safe("ILOSTAT", ilostat_youth, signal["ilostat_youth"], period))
    if signal.get("epoch_models") and not weekly:
        parts.append(safe("Epoch AI", epoch_models, period))
    if signal.get("epoch_research_use") and not weekly:
        parts.append(safe("Epoch AI", epoch_research_use, period))
    for config in [] if weekly else signal.get("lmarena", []):
        parts.append(safe("LMArena", lmarena, config, period))
    if "arxiv" in signal:
        parts.append(safe("arXiv", arxiv, signal["arxiv"], period))
    for article in [] if weekly else signal.get("wikipedia", []):
        parts.append(safe("Wikipedia", wikipedia, article, period))
    for q in signal.get("hn_queries", []):
        parts.append(safe("Hacker News", hn, q, period))
    if broad:
        from broad_sources import collect_broad  # imported here: broad_sources imports this module

        parts += collect_broad(period, broad)
    return parts
