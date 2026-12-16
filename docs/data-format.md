# `data/signals.json` format

The pipeline writes this file and the site reads it. Change the format only in a pull request that also updates the site (see `OPS.md`).

```json
{
  "schema": 1,
  "updated": "2026-10-05T12:00:00Z",
  "sample": false,
  "period": "month",
  "overall": { "period": "2026-09", "status": "unclear", "justification": "2 accelerating, 1 stabilizing, 2 unclear: accelerating leads by 1, short of the 2 needed." },
  "overall_by_period": { "2026-09": { "status": "unclear", "justification": "..." } },
  "signals": [
    { "id": "policy", "name": "Policy", "accelerating": "...", "stabilizing": "..." }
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
| `overall_by_period` | One entry per month in `entries`: `{status, justification}`, or `null` when not all signals have a reading that month. Computed by `pipeline/overall.py`: accelerating if accelerating minus stabilizing is at least 2, stabilizing if the reverse, otherwise unclear. `unclear` and `no_change` signals count for neither side; the justification lists `no_change` signals when there are any. A `no_change` entry is a reading. No model call. `pipeline/check_data.py` recomputes it and fails on a mismatch. |
| `signals` | The signals and their definitions, copied from `pipeline/config.toml` on every run. |
| `entries[].period` | The month classified, `YYYY-MM`. A signal can have no entry for a month: the site shows "no reading". |
| `entries[].status` | `accelerating` or `stabilizing` (specific evidence in that direction), `unclear` (mixed or thin evidence), or `no_change` (the sources worked and found nothing notable). A month with no entry is "no reading": every source failed. |
| `entries[].confidence` | 1 (a guess) to 5 (strong, consistent evidence). |
| `entries[].sources` | Links to the evidence the model saw, chosen by the pipeline, not by the model. |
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
