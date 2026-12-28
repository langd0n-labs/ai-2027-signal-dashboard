# Data sources

Source links shown on the site only ever point at these sources' own domains (`ALLOWED_HOSTS` in `pipeline/fetch_sources.py`), and `check_data.py` rejects any other link.

Task 1 of issue #3: the sources for each signal, and whether each one can return data for a past date. Every source below can, so every signal can be backfilled. All of them are free and need no API key. Checked on 2026-10-05.

| Source | Signals | Past dates | What the pipeline takes | Terms and notes |
| --- | --- | --- | --- | --- |
| [Federal Register API](https://www.federalregister.gov/developers/documentation/api/v1) | Policy | Yes, by publication date | Count of documents matching "artificial intelligence" this month and last month, split by type (presidential documents, final rules, proposed rules, notices), with titles and agencies for the first three | U.S. government work, public domain. |
| [FRED](https://fred.stlouisfed.org/) (Federal Reserve Bank of St. Louis) | Labor market, Economy | Yes, full history | The last 13 observations on or before the end of the month for each series in `pipeline/config.toml` | Series are revised after release, so a backfilled month sees revised numbers. Cite FRED and the original source: BLS for every series except initial jobless claims (ICSA), which come from the Department of Labor. |
| [Indeed Hiring Lab job postings tracker](https://github.com/hiring-lab/job_postings_tracker) | Labor market | Yes, daily since February 2020 | Monthly averages of the daily postings index for the 13 months up to the end of the month, for each entry in `indeed` in `pipeline/config.toml`: the US total, US Software Development, Customer Service and Administrative Assistance, and Software Development in the UK and Germany | CC BY 4.0; cite Indeed Hiring Lab. Seasonally adjusted, 1 February 2020 = 100. Updated weekly with a lag of about three weeks, so the latest month can be partial; the evidence says through which day. Indeed revised its history when it changed its seasonal adjustment in November 2024. |
| [Eurostat dissemination API](https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access/api-introduction) | Labor market | Yes, monthly | The last 13 monthly observations up to the end of the month of each `eurostat` series: EU youth unemployment (une_rt_m, under 25, seasonally adjusted) | Reuse is allowed with Eurostat acknowledged as the source. Revised after release. |
| [ILOSTAT API](https://rplumber.ilo.org/__docs__/) (International Labour Organization) | Labor market | Yes, monthly | The last 13 monthly observations up to the end of the month of the youth (15-24) unemployment rate, seasonally adjusted (UNE_DEA1_SEX_AGE_RT_M), for each country in `ilostat_youth`: Canada, Japan, South Korea and Australia | ILO data published on or after 3 May 2023 is CC BY 4.0; cite the ILO. The pipeline asks only for observations from 2024. The UK is missing because ILOSTAT has no seasonally adjusted monthly series for it. |
| [arXiv API](https://info.arxiv.org/help/api/index.html) | Technology | Yes, by submission date | Number of `cs.AI` submissions this month and last month | Ask for one request every 3 seconds. Acknowledgement: "Thank you to arXiv for use of its open access interoperability." `max_results=0` returns HTTP 500, so the pipeline asks for one result and reads the total. |
| [Epoch AI, Notable AI Models](https://epoch.ai/data/notable-ai-models) | Technology | Yes, by publication date | Models published this month and last month, with training compute | CC BY 4.0. Cite Epoch AI. The site links to the dataset page, not to model papers. |
| [LMArena leaderboard history](https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset) (Hugging Face datasets-server) | Technology | Yes, by leaderboard publish date | The overall-category #1 model and rating at the last publish date of this month and last month, and every change of #1 during the month, for the `text` and `webdev` (agentic coding) leaderboards | CC BY 4.0, no key. Arena ratings are relative, so a change of #1 matters more than a small rating move. |
| [Epoch AI, AI use in research](https://epoch.ai/data/ai-research-use) | Technology | Yes, monthly through the latest complete month | Share of examined arXiv and bioRxiv papers that acknowledge AI use, this month and last month (field-level rows only, so subfields are not double counted) | Epoch's data page says CC BY 4.0 (Creative Commons Attribution license). Cite Epoch AI. |
| [Wikimedia pageviews REST API](https://doc.wikimedia.org/generated-rest-api/) | Public opinion | Yes, monthly | Monthly user pageviews of the English Wikipedia articles Artificial_intelligence, AI_safety, Technological_unemployment and Existential_risk_from_artificial_intelligence: this month, last month and the same month a year earlier | No key. Wikimedia's pageview readme (dumps.wikimedia.org/other/pageviews/) says all Analytics datasets are CC0. Follow Wikimedia's API etiquette (descriptive User-Agent, which the pipeline sends). The year-earlier value accounts for seasonality (university terms). |
| [Hacker News Algolia API](https://hn.algolia.com/api) | All five | Yes, by creation time | The most relevant stories with at least 20 points for each query in the config, linked to their HN discussion pages | Headlines only. Links never use the URL the submitter posted.  Per-month story totals are not comparable: the index holds 368,063 stories for March 2026 and 29,607 for April, so counts are not used as a measure of attention. |

## Broad sources

Broad sources (`pipeline/broad_sources.py`, the `[[broad]]` list in `pipeline/config.toml`) are general feeds that can inform any signal. Each run fetches them once per period and adds them to every signal's evidence, under a heading that tells the model to use only the items that bear on the signal. Only items whose title is about AI are kept. A signal still needs one of its own sources to work: broad sources alone give no reading.

Each reading cites the links it rests on, and the site shows those links.

| Source | Past dates | Counts from | What the pipeline takes | Terms and notes |
| --- | --- | --- | --- | --- |
| [GOV.UK search API](https://www.gov.uk/api/search.json) | Yes, by publication date | Every month | Pages across UK government that mention "artificial intelligence" this period, with AI titles; the count this period and the one before | Open Government Licence. People, organisations and groups are left out. |
| [Pew Research Center](https://www.pewresearch.org/feed/) | Yes, by paging the feed | Every month | Posts with AI titles this period | Pew's terms of use cover content from its RSS feeds; keep its notices and cite it as "Title." Pew Research Center, Washington, D.C. (date) URL. Do not imply endorsement. Headlines and links only. |
| [World Bank Documents & Reports API](https://search.worldbank.org/api/v3/wds) | Yes, by document date | Every month | Documents with AI titles this period | Non-commercial use of the API is allowed with attribution: "The World Bank Group authorizes the use of this material subject to the terms and conditions on its website, Legal" (www.worldbank.org/en/about/legal). Headlines and links only. |
| [Federal Reserve speeches](https://www.federalreserve.gov/feeds/speeches.xml) | No (15 items held) | 2027-01 | Speeches with AI titles | Public domain; cite the Board. Stored feed. |
| [ECB press](https://www.ecb.europa.eu/rss/press.html) | No (about 3 weeks held) | 2027-01 | Press items with AI titles | Free use with the ECB cited as the source. Stored feed. |
| [EU digital strategy](https://digital-strategy.ec.europa.eu/en/rss.xml) | No (10 items held) | 2027-01 | Items with AI titles | European Commission content is CC BY 4.0. Stored feed. |

A stored feed keeps only recent items, so it cannot answer for a past period. Every run, monthly and weekly, adds its current AI items to the source cache, and a period reads them from there. It counts from its `from` month, the first full month after it was added.

## The source cache

`pipeline/source_cache.py` keeps every raw response and the stored feed items between runs, outside git. The workflows restore the newest copy from the `source-cache` release before a run, and upload a new copy after it, keeping the five newest. The release is public and the cache holds raw third-party responses, so each copy is `.xz`-compressed and then encrypted with the `SIGNALS_SOURCE_CACHE_KEY` secret. A run saves the cache even when classification fails, but never after a failed restore. `--reuse-cache` uses the newest stored response for each URL; Pew's feed pages shift as posts are added, so the pipeline removes repeated items. `run.py --reuse-cache` answers each fetch from the cache where it can, so a rerun with changed definitions sees the same evidence as the run that stored it.

## Weekly developments

The weekly update (`pipeline/weekly.py`) uses only sources that can be queried for one week, Monday to Sunday:

| Source | Weekly | Why |
| --- | --- | --- |
| Federal Register | Yes | Queried by publication date, to the day. |
| arXiv | Yes | Queried by submission date, to the day. |
| Broad sources | Yes | GOV.UK and World Bank are queried by date, Pew by feed date, and the stored feeds by item date. |
| Hacker News | Yes | Queried by creation time, to the second. |
| FRED | No, monthly context only | Monthly and quarterly series. Even weekly initial claims (ICSA) are released the Thursday after the week ends, after the Monday run. Passing them in would repeat last month's observations as if they were new this week. |
| Epoch AI | No, monthly context only | Models are added to the dataset weeks after publication, so a recent week would look empty. |
| LMArena | No, monthly context only | Leaderboard snapshots are published irregularly; a month is the smallest period that shows a change of #1. |
| Wikipedia pageviews | No, monthly context only | Queried per month. |
| Indeed Hiring Lab, Eurostat, ILOSTAT | No, monthly context only | Monthly series, and Indeed's daily data lag about three weeks, so a week would have none. |

The slower series inform only the monthly readings. The site says so above the weekly list.

## Fetch behavior

- Every source's links are capped at `MAX_LINKS_PER_SOURCE` (2) in `safe()`, so no source crowds the others out of the site's link list. Federal Register goes from 3 links to 2.
- Federal Register, LMArena, Epoch research use and Wikipedia use the `QUICK` retry settings (2 tries, 30 s timeout). Each Federal Register document type fails on its own and shows `n/a`.

## Sources considered and not used

- **Layoffs.fyi**: no public API, and its data sits in an Airtable view. Scraping it may break its terms.
- **Google Trends**: no official API.
- **GDELT DOC 2.0 API**: removed in #71. After the first request from an address, every request gets HTTP 429, so it returned no data from April 2026. #78 tracks a workaround. Its Events protest codes need no key but a large download volume.
- **YouGov**: its public data licence forbids bots and automated scripts without written permission. Ask YouGov before adding it.
- **Bank of England speeches**: its terms allow public non-commercial reuse only with permission. A permission form is linked from bankofengland.co.uk/legal.
- **UN News and UN Secretary-General feeds**: the UN terms allow personal, non-commercial use only.
- **OpenAlex**: CC0 and searchable by date, but its AI papers in a month are mostly applications of AI (medicine, finance, education), not evidence about the signals, and recent months are undercounted because indexing lags. A useful search also needs a free API key tied to an email address. Revisit with a narrower query.
- **Hugging Face daily papers**: the endpoint is undocumented, and the terms forbid republishing Hugging Face's own content, which may include its curated list.
- **Metaculus**: its terms of use allow automated access only through an API they name, and forbid republishing content without written permission.
- **World Economic Forum, IMF, OECD, BIS, Gallup**: blocked for scripts (HTTP 403, a Cloudflare challenge, or 404) when checked on 2026-12-21.
- **Congress.gov API**: needs an API key. Worth adding for policy if a key is available.

## Answers to the open questions in issue #3

- **Period length**: monthly. Most FRED series are monthly or quarterly, so a weekly period would mostly repeat the same numbers.
- **A signal with no past data**: every signal has at least one source with past data. If every source fails for a month, the pipeline writes no entry and the site shows "no reading" for that month.
