# Data sources

Source links shown on the site only ever point at these sources' own domains (`ALLOWED_HOSTS` in `pipeline/fetch_sources.py`), and `check_data.py` rejects any other link.

Task 1 of issue #3: the sources for each signal, and whether each one can return data for a past date. Every source below can, so every signal can be backfilled. All of them are free and need no API key. Checked on 2026-10-05.

| Source | Signals | Past dates | What the pipeline takes | Terms and notes |
| --- | --- | --- | --- | --- |
| [Federal Register API](https://www.federalregister.gov/developers/documentation/api/v1) | Policy | Yes, by publication date | Count of documents matching "artificial intelligence" this month and last month, split by type (presidential documents, final rules, proposed rules, notices), with titles and agencies for the first three | U.S. government work, public domain. |
| [FRED](https://fred.stlouisfed.org/) (Federal Reserve Bank of St. Louis) | Labor market, Economy | Yes, full history | The last 13 observations on or before the end of the month for each series in `pipeline/config.toml` | Series are revised after release, so a backfilled month sees revised numbers. Cite FRED and the original source: BLS for every series except initial jobless claims (ICSA), which come from the Department of Labor. |
| [arXiv API](https://info.arxiv.org/help/api/index.html) | Technology | Yes, by submission date | Number of `cs.AI` submissions this month and last month | Ask for one request every 3 seconds. Acknowledgement: "Thank you to arXiv for use of its open access interoperability." `max_results=0` returns HTTP 500, so the pipeline asks for one result and reads the total. |
| [Epoch AI, Notable AI Models](https://epoch.ai/data/notable-ai-models) | Technology | Yes, by publication date | Models published this month and last month, with training compute | CC BY 4.0. Cite Epoch AI. The site links to the dataset page, not to model papers. |
| [LMArena leaderboard history](https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset) (Hugging Face datasets-server) | Technology | Yes, by leaderboard publish date | The overall-category #1 model and rating at the last publish date of this month and last month, and every change of #1 during the month, for the `text` and `webdev` (agentic coding) leaderboards | CC BY 4.0, no key. Arena ratings are relative, so a change of #1 matters more than a small rating move. |
| [Epoch AI, AI use in research](https://epoch.ai/data/ai-research-use) | Technology | Yes, monthly through the latest complete month | Share of examined arXiv and bioRxiv papers that acknowledge AI use, this month and last month (field-level rows only, so subfields are not double counted) | Epoch's data page says CC BY 4.0 (Creative Commons Attribution license). Cite Epoch AI. |
| [Wikimedia pageviews REST API](https://doc.wikimedia.org/generated-rest-api/) | Public opinion | Yes, monthly | Monthly user pageviews of the English Wikipedia articles Artificial_intelligence, AI_safety, Technological_unemployment and Existential_risk_from_artificial_intelligence: this month, last month and the same month a year earlier | No key. Wikimedia's pageview readme (dumps.wikimedia.org/other/pageviews/) says all Analytics datasets are CC0. Follow Wikimedia's API etiquette (descriptive User-Agent, which the pipeline sends). The year-earlier value accounts for seasonality (university terms). |
| [GDELT DOC 2.0 API](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/) | Public opinion | Yes, tested back to March 2026 | Daily average tone and share of coverage for "artificial intelligence" in English-language news, averaged per month | Allows one request every 5 seconds and throttles bursts even at 20-second gaps. After one failure the pipeline skips GDELT for the rest of the run instead of stalling. |
| [Hacker News Algolia API](https://hn.algolia.com/api) | All five | Yes, by creation time | The most relevant stories with at least 20 points for each query in the config, linked to their HN discussion pages | Headlines only. Links never use the URL the submitter posted.  Per-month story totals are not comparable: the index holds 368,063 stories for March 2026 and 29,607 for April, so counts are not used as a measure of attention. |

## Weekly developments

The weekly update (`pipeline/weekly.py`) uses only sources that can be queried for one week, Monday to Sunday:

| Source | Weekly | Why |
| --- | --- | --- |
| Federal Register | Yes | Queried by publication date, to the day. |
| arXiv | Yes | Queried by submission date, to the day. |
| GDELT | Yes | Daily timeline, averaged over the week. |
| Hacker News | Yes | Queried by creation time, to the second. |
| FRED | No, monthly context only | Monthly and quarterly series. Even weekly initial claims (ICSA) are released the Thursday after the week ends, after the Monday run. Passing them in would repeat last month's observations as if they were new this week. |
| Epoch AI | No, monthly context only | Models are added to the dataset weeks after publication, so a recent week would look empty. |
| LMArena | No, monthly context only | Leaderboard snapshots are published irregularly; a month is the smallest period that shows a change of #1. |
| Wikipedia pageviews | No, monthly context only | Queried per month. |

The slower series inform only the monthly readings. The site says so above the weekly list.

## Fetch behavior

- Every source's links are capped at `MAX_LINKS_PER_SOURCE` (2) in `safe()`, so no source crowds the others out of the site's link list. Federal Register goes from 3 links to 2.
- Federal Register, LMArena, Epoch research use and Wikipedia use the `QUICK` retry settings (2 tries, 30 s timeout). Each Federal Register document type fails on its own and shows `n/a`.

## Sources considered and not used

- **Layoffs.fyi**: no public API, and its data sits in an Airtable view. Scraping it may break its terms.
- **Google Trends**: no official API.
- **GDELT Events protest codes**: no key, but it means a large download volume. A possible follow-up for public opinion.
- **Congress.gov API**: needs an API key. Worth adding for policy if a key is available.

## Answers to the open questions in issue #3

- **Period length**: monthly. Most FRED series are monthly or quarterly, so a weekly period would mostly repeat the same numbers.
- **A signal with no past data**: every signal has at least one source with past data. If every source fails for a month, the pipeline writes no entry and the site shows "no reading" for that month.
