# Running the pipeline

## Locally

```sh
pip install -r pipeline/requirements.txt
python pipeline/test_pipeline.py                     # unit tests, no network
python pipeline/run.py --period 2026-09 --dry-run    # print the evidence; no LLM call, nothing written
ANTHROPIC_API_KEY=... python pipeline/run.py         # classify the last complete month (Anthropic, per config.toml)
SIGNALS_LLM_PROVIDER=openai SIGNALS_LLM_MODEL=gpt-5 LLM_API_KEY=... python pipeline/run.py   # any OpenAI-compatible API
SIGNALS_LLM_PROVIDER=ollama SIGNALS_LLM_MODEL=qwen2.5:7b python pipeline/run.py   # same, with a local model and no key
python pipeline/weekly.py --dry-run                  # print the weekly evidence for the last complete week; no LLM call
ANTHROPIC_API_KEY=... python pipeline/weekly.py      # weekly developments for the last complete week, into data/weekly.json
python pipeline/check_data.py                        # check data/signals.json (and data/weekly.json) against docs/data-format.md
python3 -m http.server -d site 8000                  # preview the site at http://localhost:8000
```

- **Config:** the LLM provider, model, effort and `max_tokens` come from `pipeline/config.toml`, and so does `base_url` for `openai`. `SIGNALS_LLM_PROVIDER`, `SIGNALS_LLM_MODEL`, `SIGNALS_LLM_EFFORT` and `SIGNALS_LLM_BASE_URL` override them. Three providers are implemented:

  | Provider | Covers | Key |
  | --- | --- | --- |
  | `anthropic` | Claude | `ANTHROPIC_API_KEY` |
  | `openai` | Any OpenAI-compatible API, chosen by `base_url` in `config.toml` or `SIGNALS_LLM_BASE_URL`: OpenAI (`https://api.openai.com/v1`, the value in `config.toml`), Gemini (`https://generativelanguage.googleapis.com/v1beta/openai`), Groq (`https://api.groq.com/openai/v1`), OpenRouter (`https://openrouter.ai/api/v1`) and others. The model must support JSON-schema structured output. `max_tokens` is sent as `max_completion_tokens`, and `effort`, when set, as `reasoning_effort`; remove `effort` for a server that rejects it. | `LLM_API_KEY` |
  | `ollama` | A local model | none |

  The `ollama` provider needs [Ollama](https://ollama.com) running with the model pulled, and reads `OLLAMA_HOST` (default `localhost:11434`).
- **Backfill:** any month before the last complete month is marked `backfill` automatically.
- **Month cap:** a run covers at most 12 months unless `--force` is passed.
- **Exit codes:**

  | Code | Meaning |
  | --- | --- |
  | 0 | Every signal was classified. |
  | 3 | Incomplete: some signals failed to classify or had no source data. The rest were written. |
  | 4 | Nothing was written, because no source returned data. |
  | Anything else | A crash. |

- **Run summary:** if `RUN_SUMMARY` names a file, a Markdown summary goes there. It lists failed signals, months with no reading, and sources that failed or were skipped.

## In GitHub Actions

**Update signals** (`.github/workflows/update_signals.yml`) runs on the 10th of each month for the month before. It can also be run by hand with a month range. Data is published with no human in the loop:

1. Check the App settings before any classification calls.
2. Classify, then validate `data/signals.json` with `check_data.py`. A crash or no source data stops publication.
3. Create a repository-scoped App installation token, push the data branch, and open a PR against `main`.
4. Enable squash auto-merge. The normal **data-check** workflow validates the PR. The update job waits up to ten minutes for merge.
5. The App-authenticated merge triggers **Deploy site** through its push to `main`.

If some signals fail or have no source data, the job publishes the remaining results and includes a partial summary. It then ends red. If no files change, it opens no PR.

**Update weekly developments** (`.github/workflows/update_weekly.yml`) runs every Monday for the ISO week (Monday to Sunday, UTC) that just ended. It can also be run by hand for one week. It publishes `data/weekly.json` through the same App, environment, secrets, data PR and auto-merge path as **Update signals**, and never writes `data/signals.json`. Exit codes match `run.py`: 3 when some signals had no data or failed (published, shown on the site, job ends red), 4 when nothing could be summarized (nothing published).

- **Model:** the same `[llm]` settings and `SIGNALS_LLM_*` overrides as the monthly run.
- **Call volume:** one LLM call per signal per week, so 5 calls a week (about 22 a month, next to the 5 monthly calls). Each prompt is roughly 1,500 to 2,500 input tokens: the signal's own sources plus up to 8 titles from each broad source, and each answer is capped by `max_tokens` (4,000, including thinking). Expect well under 30,000 tokens a week in total.
- **Source requests:** about 27 a week: Federal Register 2, arXiv 2, Hacker News 15, and about 8 for the broad sources (GOV.UK 2, Pew 1 or 2, World Bank 1, three stored feeds). The run takes a few minutes.

**data-check** (`.github/workflows/data-check.yml`) runs pipeline tests on every PR, including automated data PRs. It also runs `pipeline/check_data.py` when the PR changes `data/`. Invalid data blocks merge.

**Deploy site** (`.github/workflows/pages.yml`) runs when `site/`, `data/signals.json` or the workflow changes on `main`, and by manual dispatch. It copies `site/` and only `data/signals.json` into a build directory, so `data/evidence/` and other files under `data/` are not published. It pushes that directory to the root of the `gh-pages` branch, which GitHub Pages serves. It keeps `pr-preview/` on that branch.

**Preview site** (`.github/workflows/preview.yml`) builds the same directory for each pull request that changes `site/` or `data/signals.json`, and pushes it to `pr-preview/pr-<number>/` on `gh-pages`. A bot comment on the PR links to the preview, for example `https://ai-signals.langd0n.com/pr-preview/pr-12/`. Each push to the PR updates the preview and the comment. The preview is removed when the PR closes. Maintainers open the link in the comment; it can take a minute after the job finishes for GitHub Pages to serve it. Previews are public, like the site.

- The preview job uses no environment and no secret. It never sees `ANTHROPIC_API_KEY` or the App credentials. It pushes only under `pr-preview/` on `gh-pages`, never to the site root.
- **Fork PRs get no preview.** Their `GITHUB_TOKEN` is read-only, so the job is skipped. To preview a fork PR, push its branch to this repository and open a PR from there.

Every action uses a full commit SHA. The `anthropic` dependency uses an exact version. The built-in `GITHUB_TOKEN` has only `contents: read`, except in **Deploy site** and **Preview site**, which need `contents: write` to push `gh-pages` (and `pull-requests: write` for the preview comment).

### One-time setup (a repository admin)

Follow the [GitHub App setup checklist](github-app-setup.md). It covers the App, the `signals` environment, branch protection, auto-merge, and Pages.

### Trust boundary

Restrict the `signals` environment to `main`. Keep the LLM key (`ANTHROPIC_API_KEY`, or `LLM_API_KEY` for another provider), `SIGNALS_APP_CLIENT_ID`, and `SIGNALS_APP_PRIVATE_KEY` there. The App private key is available only to the configuration preflight and token action. The classifier shell receives no App credential. The token is created after classification and local validation to avoid its one-hour expiry during long runs. Only the publication step receives the token. The token action revokes it after the job.

Protect the App credential and workflow code on `main` with code-owner review. The App has no bypass permission. Data PRs need the required `data-check` from GitHub Actions. The update workflow does not post a substitute success status. Repository writers remain trusted to propose data for publication. Code changes require code-owner review; `data/` has no code owner.

GitHub creates approval-required workflows for PRs opened, synchronized, or reopened with `GITHUB_TOKEN`. App installation tokens avoid that approval requirement. See [GitHub's token documentation](https://docs.github.com/en/actions/concepts/security/github_token).

### Switching the LLM provider

The workflow passes `secrets.ANTHROPIC_API_KEY` as `ANTHROPIC_API_KEY` and `secrets.LLM_API_KEY` as `LLM_API_KEY`. The `anthropic` provider reads only `ANTHROPIC_API_KEY` and the `openai` provider reads only `LLM_API_KEY`; neither falls back to the other, and a run fails if the chosen provider's key is missing. The default Anthropic setup needs no change. To switch, in the `signals` environment add the secret `LLM_API_KEY` for the new provider, and set the repository variables `SIGNALS_LLM_PROVIDER` (`anthropic` or `openai`), `SIGNALS_LLM_MODEL`, and, for an `openai`-compatible server other than OpenAI, `SIGNALS_LLM_BASE_URL`. `SIGNALS_LLM_EFFORT` is optional. With `openai`, the `effort` from `config.toml` is sent as `reasoning_effort`; remove it there if the server rejects it.

### The first backfill

Run **Update signals** by hand with `from` set to six months before launch and `to` left empty. That is 30 LLM calls, and it takes about 10 to 30 minutes, mostly waiting on arXiv rate limits.

### The source cache

Both update workflows need the `SIGNALS_SOURCE_CACHE_KEY` secret in the `signals` environment: a long random passphrase, for example the output of `openssl rand -base64 48`. Keep a copy in a password manager; without it the stored feed items cannot be read. Changing it makes earlier copies unreadable. To change it: restore the newest copy with the old key as shown below, set the new key, and upload a copy encrypted with the new key as the newest asset (the same `tar` and `openssl enc` commands as the Save step).

To use the cache on another machine, download the newest asset and decrypt it with the same key:

```sh
asset="$(gh release view source-cache --json assets --jq '[.assets[].name | select(startswith("source-cache-"))] | sort | last')"
gh release download source-cache --pattern "$asset"
mkdir -p cache
openssl enc -d -aes-256-cbc -pbkdf2 -pass env:SIGNALS_SOURCE_CACHE_KEY -in "$asset" | tar -C cache -xJf -
```

If the newest copy is damaged, every run stops at "Restore the source cache". Delete that asset from the release (`gh release delete-asset source-cache <asset>`); the next run restores the copy before it.

### Rerunning with the same evidence

To classify months again after a definition changes, run `python pipeline/run.py --from YYYY-MM --to YYYY-MM --reuse-cache` with the source cache restored (see above). Add `--force` for more than 12 months. Each fetch is answered from the cache where it holds a response, so only the definitions change. When a broad source that accepts past dates is added, rerun without `--reuse-cache`, so the new source is fetched for every month.
