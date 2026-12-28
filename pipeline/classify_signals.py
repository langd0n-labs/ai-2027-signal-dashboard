"""Ask the configured LLM to classify one signal for one month from the collected evidence.

classify() also serves the weekly developments (weekly.py), which pass their own system prompt, schema and check."""

from fetch_sources import evidence_lines

STATUSES = ("accelerating", "slowing", "unclear", "no_change")
MAX_JUSTIFICATION = 400  # characters; the prompt asks for at most 300

SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": list(STATUSES)},
        "justification": {"type": "string"},
        "confidence": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
        "sources": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["status", "justification", "confidence", "sources"],
    "additionalProperties": False,
}

SYSTEM = """You are a signal analyst for a public dashboard that tracks whether the world is moving toward the "AI 2027" scenario (Kokotajlo et al., AI Futures Project, 2025).

You classify one signal for one calendar month:
- "accelerating": specific evidence shows movement toward the scenario, as defined for this signal.
- "slowing": specific evidence shows movement away from it, as defined for this signal. Slowing needs evidence, as accelerating does. It is not the default for a quiet month.
- "unclear": the evidence is mixed or thin.
- "no_change": the sources worked and found nothing notable this month, in either direction.

Rules:
- Use only the evidence provided. Do not use anything you know about events after the end of the month being classified.
- Compare this month with the month before and with the longer series where given. A level alone is not a trend.
- Counts of news stories and documents reflect attention, not outcomes. Weigh them accordingly.
- Some sources may be marked unavailable. Do not guess what they would have shown.
- Monthly economic series are published late. The latest observation is often one month before the month being classified, and JOLTS lags two months. Judge the trend from the latest observations available; a missing final month is not evidence.
- justification: one or two plain sentences, at most 300 characters, that a general reader can follow, naming the evidence that decided it.
- confidence: 1 (a guess) to 5 (strong, consistent evidence).
- sources: the numbers of the links below that the reading rests on, most important first, at most 6. Cite only links that support it directly. Return an empty list if no link does."""


MAX_CITED = 6


def build_prompt(signal, period, evidence, links=()):
    lines = [
        f"Signal: {signal['name']}",
        f"Month: {period}",
        f"Accelerating means: {signal['accelerating']}",
        f"Slowing means: {signal['slowing']}",
        "",
        "Evidence:",
    ]
    # Tell the model which sources worked and found nothing, apart from those that failed.
    by_status = {s: {part["source"] for part in evidence if part["status"] == s} for s in ("ok", "empty", "failed")}
    if by_status["empty"] - by_status["ok"]:
        lines.insert(-1, f"Sources that worked but found nothing: {', '.join(sorted(by_status['empty'] - by_status['ok']))}.")
    if by_status["failed"]:
        lines.insert(-1, f"Sources unavailable: {', '.join(sorted(by_status['failed']))}.")
    lines += evidence_lines(evidence)
    if links:
        lines += ["", "Links you can cite:"]
        lines += [f"[{i}] {link['title']}" for i, link in enumerate(links, 1)]
    return "\n".join(lines)


def checker(links):
    """validate(), then swap the cited link numbers for the pipeline's own links (at most MAX_CITED).
    A number that names no link is dropped: a bad citation must not cost the reading."""

    def check(result):
        nums = result.get("sources")
        if not isinstance(nums, list):
            raise ValueError(f"bad source numbers {nums!r}")
        good = [n for n in dict.fromkeys(nums) if type(n) is int and 1 <= n <= len(links)]
        return {**validate(result), "sources": [links[n - 1] for n in good][:MAX_CITED]}

    return check


def validate(result):
    """The schema is enforced by the API, but a different provider or a bug must not write bad data."""
    if result.get("status") not in STATUSES:
        raise ValueError(f"bad status: {result.get('status')!r}")
    if result.get("confidence") not in (1, 2, 3, 4, 5):
        raise ValueError(f"bad confidence: {result.get('confidence')!r}")
    if not isinstance(result.get("justification"), str) or not result["justification"].strip():
        raise ValueError("empty justification")
    if len(result["justification"]) > MAX_JUSTIFICATION:
        raise ValueError(f"justification longer than {MAX_JUSTIFICATION} characters")
    return {"status": result["status"], "justification": result["justification"].strip(), "confidence": result["confidence"]}


def classify(llm, prompt, system=SYSTEM, schema=SCHEMA, check=validate):
    """Return (checked result, model that served it). Only the providers below are implemented.
    weekly.py and briefs.py pass their own system prompt, schema and check; the call path is shared."""
    if llm["provider"] == "anthropic":
        return _anthropic(llm, prompt, system, schema, check)
    if llm["provider"] == "ollama":
        return _ollama(llm, prompt, system, schema, check)
    if llm["provider"] == "openai":
        return _openai(llm, prompt, system, schema, check)
    raise ValueError(f"LLM provider {llm['provider']!r} is not implemented; add a branch in classify_signals.py")


def _anthropic(llm, prompt, system, schema, check):
    import json
    import os

    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:  # each provider has its own key, so a key never reaches another provider's endpoint
        raise RuntimeError("ANTHROPIC_API_KEY is not set (provider is anthropic)")

    import anthropic

    response = anthropic.Anthropic(api_key=key).messages.create(
        model=llm["model"],
        max_tokens=llm["max_tokens"],
        thinking={"type": "adaptive"},
        output_config={"effort": llm["effort"], "format": {"type": "json_schema", "schema": schema}},
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("model declined to classify")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("response hit max_tokens")
    text = next(b.text for b in response.content if b.type == "text")
    return check(json.loads(text)), response.model


def _post_json(url, body, headers=None):
    import json
    import urllib.error
    import urllib.request

    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:  # the body says why, e.g. "model not found" or "invalid API key"
        raise RuntimeError(f"HTTP {e.code} from {url}: {e.read().decode(errors='replace')[:200]}") from None


def _ollama(llm, prompt, system, schema, check):
    """A local model through Ollama (https://ollama.com), for running without an API key. OLLAMA_HOST overrides the address."""
    import json
    import os

    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    if "://" not in host:
        host = "http://" + host
    num_ctx = llm.get("ollama_num_ctx", 8192)  # Ollama's default window (2048-4096) silently drops the start of a longer prompt, i.e. the instructions
    body = {
        "model": llm["model"],
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        "format": schema,  # Ollama constrains the output to this JSON Schema
        "stream": False,
        "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": min(llm["max_tokens"], llm.get("ollama_cap", 1024))},
    }
    reply = _post_json(f"{host}/api/chat", body)
    if reply.get("prompt_eval_count", 0) >= num_ctx - body["options"]["num_predict"]:
        raise RuntimeError("prompt may have been truncated to fit the context window")
    if reply.get("done_reason") == "length":
        raise RuntimeError("response hit max_tokens")
    return check(json.loads(reply["message"]["content"])), reply.get("model", llm["model"])


def _openai(llm, prompt, system, schema, check):
    """Any OpenAI-compatible chat completions API (OpenAI, Gemini, Groq, OpenRouter, ...), chosen by base_url."""
    import json
    import os

    key = os.environ.get("LLM_API_KEY")
    if not key:  # never ANTHROPIC_API_KEY: it would be sent as a Bearer token to base_url
        raise RuntimeError("LLM_API_KEY is not set (provider is openai)")
    if not llm.get("base_url"):
        raise RuntimeError("base_url is not set; set it in config.toml or SIGNALS_LLM_BASE_URL")
    base = llm["base_url"].rstrip("/")
    body = {
        "model": llm["model"],
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        # No temperature: reasoning models reject it. max_completion_tokens caps output including reasoning.
        "max_completion_tokens": llm["max_tokens"],
        "response_format": {"type": "json_schema", "json_schema": {"name": "classification", "strict": True, "schema": schema}},
    }
    if llm.get("effort"):  # some OpenAI-compatible servers reject reasoning_effort; remove effort from config.toml for those
        body["reasoning_effort"] = llm["effort"]
    reply = _post_json(f"{base}/chat/completions", body, {"Authorization": f"Bearer {key}"})
    choice = reply["choices"][0]
    if choice["message"].get("refusal"):
        raise RuntimeError("model declined to classify")
    if choice.get("finish_reason") == "length":
        raise RuntimeError("response hit the token limit")
    return check(json.loads(choice["message"]["content"])), reply.get("model", llm["model"])
