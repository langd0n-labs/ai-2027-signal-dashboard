# `data/signals.json` format

The pipeline writes this file and the site reads it. Change the format only in a pull request that also updates the site (see `OPS.md`).

```json
{
  "schema": 1,
  "updated": "2026-10-05T12:00:00Z",
  "sample": false,
  "period": "month",
  "overall": { "period": "2026-09", "status": "unclear", "justification": "2 accelerating, 1 slowing, 2 unclear: accelerating leads by 1, short of the 2 needed.", "seconds": 600, "change_seconds": -30 },
  "overall_by_period": { "2026-09": { "status": "unclear", "justification": "...", "seconds": 600, "change_seconds": -30 } },
  "share": "AI Singularity Signals · Sep 2026\n10m to midnight\nhttps://ai-signals.langd0n.com/?m=2026-09",
  "signals": [
    { "id": "policy", "name": "Policy", "accelerating": "...", "slowing": "..." }
  ],
  "entries": [
    {
      "signal": "policy",
      "period": "2026-09",
      "status": "accelerating",
      "justification": "One or two sentences.",
      "confidence": 4,
      "sources": [{ "title": "...", "url": "https://..." }],
      "provider": "anthropic",
      "model": "claude-opus-5",
      "run": "scheduled",
      "classified_at": "2026-10-05T12:00:00Z"
    }
  ]
}
```

| Field | Meaning |
| --- | --- |
| `schema` | Format version. Increase it when a change would break the site. |
| `updated` | When the pipeline last wrote the file (UTC). |
| `sample` | `true` while the file holds hand-written sample data. The site shows a banner. The first real run removes all sample entries. |
| `period` | Length of one period. Only `"month"` is used. |
| `overall` | The newest month's entry of `overall_by_period`, with its `period`. `null` if that month has no overall. |
| `overall_by_period` | One entry per month in `entries`: `{status, justification, seconds, change_seconds}`, or `null` when not all signals have a reading that month. Computed by `pipeline/overall.py`: accelerating if accelerating minus slowing is at least 2, slowing if the reverse, otherwise unclear. `unclear` and `no_change` signals count for neither side; the justification lists `no_change` signals when there are any. A `no_change` entry is a reading. `seconds` is the cumulative clock, in seconds to midnight after that month: it starts at 900 before the first month, moves `STEP_SECONDS` (14) closer for each accelerating signal and 14 back for each slowing signal. It does not go below 0; a later month can move it back. `change_seconds` is that month's move (negative: closer). A month with `null` does not move the clock. No model call. `pipeline/check_data.py` recomputes it and fails on a mismatch. |
| `share` | Plain-text summary of the newest month: a title line, the clock (`10m 30s to midnight`), and the site link with the month (`?m=YYYY-MM`), so each month's link gets a fresh link preview. Without the clock fields, the clock line is the overall status (`Overall: unclear`). Built by `pipeline/share.py` from the readings only (no model text); the site's Share button copies it. `null` when `overall` is `null`, which includes a newest month without readings from all signals. `check_data.py` rebuilds it and fails on a mismatch. |
| `signals` | The signals and their definitions, copied from `pipeline/config.toml` on every run. |
| `entries[].period` | The month classified, `YYYY-MM`. A signal can have no entry for a month: the site shows "no reading". |
| `entries[].status` | `accelerating` or `slowing` (specific evidence in that direction), `unclear` (mixed or thin evidence), or `no_change` (the sources worked and found nothing notable). A month with no entry is "no reading": every source failed. Before December 2026, `slowing` was named `stabilizing`; the site still reads the old name. |
| `entries[].confidence` | 1 (a guess) to 5 (strong, consistent evidence). |
| `entries[].sources` | Links the reading rests on, at most 6. The model cites them by number from the links in its evidence, and the pipeline swaps the numbers for its own links, so every link is one the pipeline fetched. If the model cites none, the first links of the signal's own sources. |
| `entries[].provider`, `model` | Which LLM classified the entry. `model` is the model that served the request. |
| `entries[].run` | `backfill` for months classified after the fact, `scheduled` for the monthly run. |

The full evidence sent to the model for each month is in `data/evidence/YYYY-MM.json`.

## `data/briefs/YYYY-MM.json`

Written by `pipeline/briefs.py` after classification; the site reads it for `brief.html`. A month without the file shows an empty state.

- `signals.<id>`: `short_version`, `what_happened`, `what_would_change` (model-written; `null` when dropped by the number check), and `figures`, `chart`, `news`, `evidence_summary` (computed from the evidence, not by the model).
- `monthly`: `headline`, `month_paragraph`, `signal_summaries`, `across_signals`, `watch_next` (model-written), or `null`.
- `thin_evidence`: signals with confidence 2 or lower and what their evidence consisted of.
- The model may only state numbers that appear in that month's evidence or classification. A failing field is retried once, then dropped.
- Backfill one month: `python pipeline/briefs.py --period YYYY-MM` (6 model calls plus retries).

# `data/weekly.json` format

The weekly developments (`pipeline/weekly.py`). A separate file, so a weekly run never touches the monthly readings. Each run replaces it with the latest complete week. The site shows it in its own section and handles the file being absent.

```json
{
  "schema": 1,
  "window": { "week": "2026-W43", "start": "2026-10-19", "end": "2026-10-25" },
  "comparison": { "week": "2026-W42", "start": "2026-10-12", "end": "2026-10-18" },
  "published": "2026-10-26T14:05:00Z",
  "provider": "anthropic",
  "model": "claude-opus-5",
  "signals": [
    {
      "id": "policy",
      "name": "Policy",
      "state": "developments",
      "developments": [{ "summary": "One sentence.", "sources": [{ "title": "...", "url": "https://..." }] }],
      "failed_sources": ["Pew Research"]
    }
  ]
}
```

| Field | Meaning |
| --- | --- |
| `window` | The evidence window: one ISO week, Monday to Sunday, UTC. |
| `comparison` | The week before, which the evidence is compared with. |
| `published` | When the pipeline wrote the file (UTC). |
| `provider`, `model` | Which LLM wrote the summaries. |
| `signals[].state` | `developments`: at least one development. `none`: the sources worked and nothing notable happened. `no_data`: every source failed. `failed`: the sources worked but the summary could not be made. |
| `signals[].developments` | At most three. Each `sources` list is non-empty: the model cites links by number and the pipeline fills in the links, so every URL comes from a source on the allowed hosts. |
| `signals[].failed_sources` | Sources that failed this week. The summary was made without them. |

The evidence sent to the model for each week is in `data/evidence/YYYY-Www.json`. `check_data.py` checks this file too.

## `data/feed.xml`

An RSS 2.0 feed of the monthly readings, published at `/feed.xml`. One item per month with an overall reading, newest first, at most 24. The title is the month and the clock (`November 2026: 6m 36s to midnight`). The body is HTML: the month's clock picture when `data/clock/` has one, the clock and the AI 2027 pace, the month's move, the first paragraph of that month's brief (`monthly.month_paragraph`; without a brief, the overall status and its count), each signal's status in words, and a link to the brief, which is also the item's link. The brief paragraph is the feed's only model-written text. `pipeline/briefs.py` rebuilds the feed after it writes a brief. `pipeline/run.py` rewrites it with `signals.json`; `python pipeline/feed.py` rebuilds it by hand. `check_data.py` fails if it does not match `signals.json`, `data/briefs/` and `data/clock/`.

## `data/clock/clock-YYYY-MM.png`

A 1200x630 picture of the clock for one month: the dial, the time to midnight, the AI 2027 pace, the month and the site address. `pipeline/clock_image.js` makes it in the monthly workflow by photographing `site/card.html` in a headless browser, so it matches the site's own drawing. It is made only for the newest month, when it has a clock reading; earlier pictures stay as they were. The deploy also publishes the newest one as `/clock.png`, the link-preview image (`og:image`) of the home page and the brief page. Each RSS item shows its month's picture.
