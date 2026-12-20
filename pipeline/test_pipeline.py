"""Run with: python pipeline/test_pipeline.py"""

import unittest

from check_data import problems, weekly_problems
from classify_signals import build_prompt, validate
from fetch_sources import _period_avg, allowed, bounds, collect, epoch_research_use, federal_register, lmarena, month_bounds, prev_month, prev_period, safe, wikipedia
from run import last_complete_month, merge, month, months

SIGNALS = [{"id": i, "name": i, "accelerating": "a", "stabilizing": "s"} for i in ("policy", "labor")]


def entry(signal, period, status="unclear"):
    return {"signal": signal, "period": period, "status": status}


class Periods(unittest.TestCase):
    def test_month_math(self):
        self.assertEqual(prev_month("2026-01"), "2025-12")
        self.assertEqual(months("2025-11", "2026-02"), ["2025-11", "2025-12", "2026-01", "2026-02"])
        self.assertEqual(month_bounds("2028-02")[1].day, 29)

    def test_last_complete_month(self):
        from datetime import date
        self.assertEqual(last_complete_month(date(2026, 1, 3)), "2025-12")

    def test_month_rejects_bad_input(self):
        for bad in ("2026-13", "2026-1", "26-01", "2026-01; rm -rf /", None):
            with self.assertRaises(Exception):
                month(bad)


class Merge(unittest.TestCase):
    def test_replaces_same_key_and_keeps_others(self):
        doc = {"entries": [entry("policy", "2026-04"), entry("labor", "2026-04")]}
        out = merge(doc, [entry("policy", "2026-04", "accelerating")], SIGNALS, "now")
        self.assertEqual([(e["signal"], e["status"]) for e in out["entries"]], [("policy", "accelerating"), ("labor", "unclear")])

    def test_drops_sample_entries(self):
        doc = {"sample": True, "entries": [entry("labor", "2026-04")]}
        out = merge(doc, [entry("policy", "2026-05")], SIGNALS, "now")
        self.assertFalse(out["sample"])
        self.assertEqual(len(out["entries"]), 1)

    def test_sorted_by_period_then_config_order(self):
        out = merge({}, [entry("labor", "2026-05"), entry("policy", "2026-05"), entry("labor", "2026-04")], SIGNALS, "now")
        self.assertEqual([(e["period"], e["signal"]) for e in out["entries"]], [("2026-04", "labor"), ("2026-05", "policy"), ("2026-05", "labor")])


class Validate(unittest.TestCase):
    def test_accepts_good(self):
        self.assertEqual(validate({"status": "stabilizing", "justification": " ok ", "confidence": 3})["justification"], "ok")

    def test_rejects_bad(self):
        for bad in ({"status": "up", "justification": "x", "confidence": 3},
                    {"status": "unclear", "justification": "x", "confidence": 9},
                    {"status": "unclear", "justification": " ", "confidence": 2}):
            with self.assertRaises(ValueError):
                validate(bad)


class Gdelt(unittest.TestCase):
    def test_period_avg(self):
        pts = [{"date": "20260401T000000Z", "value": 1.0}, {"date": "20260402T000000Z", "value": 3.0}, {"date": "20260301T000000Z", "value": 9}]
        self.assertEqual(_period_avg(pts, "2026-04"), 2.0)
        self.assertIsNone(_period_avg(pts, "2026-05"))


class Sources(unittest.TestCase):
    def test_failed_source_is_marked_failed(self):
        def boom(period):
            raise TimeoutError
        self.assertEqual(safe("X", boom, "2026-04")["status"], "failed")

    def test_links_off_the_allowlist_are_dropped(self):
        out = safe("X", lambda p: {"source": "X", "status": "ok", "lines": [], "links": [
            {"title": "ok", "url": "https://news.ycombinator.com/item?id=1"},
            {"title": "bad", "url": "https://evil.example/x"}]}, "2026-04")
        self.assertEqual([link["title"] for link in out["links"]], ["ok"])
        many = safe("X", lambda p: {"source": "X", "status": "ok", "lines": [], "links": [
            {"title": str(i), "url": "https://news.ycombinator.com/item?id=1"} for i in range(5)]}, "2026-04")
        self.assertEqual(len(many["links"]), 2)
        self.assertFalse(allowed({"url": "https://fred.stlouisfed.org.evil.example/"}))


def arena_row(day, model, rating):
    return {"row": {"model_name": model, "organization": "org", "rating": rating, "leaderboard_publish_date": day}}


class NewSources(unittest.TestCase):
    def run_with(self, fn, body_for, *args):
        import json
        from unittest import mock
        import fetch_sources
        fetch_sources._research_use_rows.cache_clear()

        def fake_get(url, **kw):
            body = body_for(url)
            return body if isinstance(body, str) else json.dumps(body)

        with mock.patch("fetch_sources.get", fake_get):
            return fn(*args)

    def test_lmarena_reports_both_ends_and_changes(self):
        rows = [arena_row("2026-10-12", "A", 1500.0), arena_row("2026-10-28", "B", 1540.0), arena_row("2026-11-05", "B", 1541.0),
                arena_row("2026-11-22", "C", 1538.9), arena_row("2026-11-22", "B", 1530.0)]
        out = self.run_with(lmarena, lambda url: {"rows": rows, "num_rows_total": len(rows)}, "text", "2026-11")
        text = "\n".join(out["lines"])
        self.assertEqual(out["status"], "ok")
        self.assertIn("C (org) rated 1538.9 on 2026-11-22", text)
        self.assertIn("B (org) rated 1540.0 on 2026-10-28", text)
        self.assertIn("2026-11-22: C (org) took #1", text)
        self.assertEqual(text.count("took #1"), 1)

    def test_lmarena_no_publish_this_month_is_empty(self):
        out = self.run_with(lmarena, lambda url: {"rows": [arena_row("2026-10-28", "B", 1540.0)], "num_rows_total": 1}, "text", "2026-11")
        self.assertEqual(out["status"], "empty")

    def test_lmarena_pages_until_all_rows_and_encodes_where(self):
        import urllib.parse
        rows = [arena_row(f"2026-11-{d:02d}", "B", 1500.0 + d) for d in range(1, 8)]
        seen = []

        def body(url):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            seen.append(q)
            off = int(q["offset"][0])
            return {"rows": rows[off:off + 3], "num_rows_total": len(rows)}

        out = self.run_with(lmarena, body, "text", "2026-11")
        self.assertEqual([int(q["offset"][0]) for q in seen], [0, 3, 6])
        self.assertIn("rated 1507.0 on 2026-11-07", "\n".join(out["lines"]))
        self.assertEqual(seen[0]["where"][0], "\"category\"='overall' AND \"rank\"=1 AND \"leaderboard_publish_date\">='2026-10-01' AND \"leaderboard_publish_date\"<='2026-11-30'")

    def test_lmarena_raises_when_still_incomplete(self):
        with self.assertRaises(RuntimeError):
            self.run_with(lmarena, lambda url: {"rows": [arena_row("2026-11-01", "B", 1500.0)], "num_rows_total": 10**6}, "text", "2026-11")

    def test_lmarena_dates_are_plain_strings(self):
        # lmarena() compares and slices leaderboard_publish_date as 'YYYY-MM-DD' text
        out = self.run_with(lmarena, lambda url: {"rows": [arena_row("2026-11-05", "B", 1500.0)], "num_rows_total": 1}, "text", "2026-11")
        self.assertEqual(out["status"], "ok")

    def test_lmarena_no_last_month_is_not_a_change(self):
        rows = [arena_row("2026-11-05", "B", 1500.0), arena_row("2026-11-20", "B", 1501.0)]
        text = "\n".join(self.run_with(lmarena, lambda url: {"rows": rows, "num_rows_total": 2}, "text", "2026-11")["lines"])
        self.assertIn("No leaderboard last month", text)
        self.assertNotIn("took #1", text)

    def test_epoch_blank_examined_is_skipped(self):
        csv_text = "source,field,subfield,period,examined,acknowledged,acknowledged_v1\narxiv,math,,2026-11,100,50,\narxiv,stat,,2026-11,,,\n"
        out = self.run_with(epoch_research_use, lambda url: csv_text, "2026-11")
        self.assertIn("50.0% of 100 papers", out["lines"][1])

    def test_federal_register_one_type_failing_keeps_the_rest(self):
        def body(url):
            if "type%5D%5B%5D=RULE" in url:
                raise OSError("down")
            return {"count": 2, "results": []}

        out = self.run_with(federal_register, body, "ai", "2026-11")
        self.assertIn("final rules n/a (was n/a)", out["lines"][0])
        self.assertIn("notices 2 (was 2)", out["lines"][0])

    def test_federal_register_for_a_week_uses_week_dates_and_wording(self):
        seen = []
        out = self.run_with(federal_register, lambda url: seen.append(url) or {"count": 1, "results": []}, "ai", "2026-W43")
        self.assertIn("this week (the week before in brackets)", out["lines"][0])
        self.assertTrue(any("2026-10-19" in u and "2026-10-25" in u for u in seen))
        self.assertTrue(any("2026-10-12" in u and "2026-10-18" in u for u in seen))

    def test_epoch_research_use_sums_field_rows_only(self):
        csv_text = "source,field,subfield,period,examined,acknowledged,acknowledged_v1\n" + "\n".join([
            "arxiv,math,,2026-11,100,50,", "arxiv,math,math.AC,2026-11,10,5,", "arxiv,stat,,2026-11,100,10,",
            "arxiv,math,,2026-10,100,20,"])
        out = self.run_with(epoch_research_use, lambda url: csv_text, "2026-11")
        self.assertIn("arxiv: 30.0% of 200 papers this month, 20.0% of 100 papers the month before", out["lines"][1])

    def test_wikipedia_three_points_and_missing_month(self):
        items = [{"timestamp": "2025110100", "views": 5}, {"timestamp": "2026110100", "views": 12345}]
        seen = []
        out = self.run_with(wikipedia, lambda url: seen.append(url) or {"items": items}, "AI_safety", "2026-11")
        self.assertIn("12,345 this month, n/a last month, 5 in the same month a year earlier", out["lines"][0])
        self.assertTrue(seen[0].endswith("/monthly/20251101/20261130"))

    def test_federal_register_splits_by_type(self):
        counts = {"PRESDOCU": 0, "RULE": 7, "PRORULE": 4, "NOTICE": 11}
        seen = []

        def body(url):
            seen.append(url)
            t = next(t for t in counts if f"%5D%5B%5D={t}" in url or f"type%5D%5B%5D={t}" in url)
            docs = [{"title": f"{t} doc", "html_url": "https://www.federalregister.gov/d/1", "agencies": [{"name": "Agency"}]}] if counts[t] else []
            return {"count": counts[t], "results": docs}

        out = self.run_with(federal_register, body, "ai", "2026-11")
        text = "\n".join(out["lines"])
        self.assertIn("final rules 7 (was 7)", text)
        self.assertIn("Total 22", text)
        self.assertIn("- RULE doc (Agency)", text)
        self.assertNotIn("NOTICE doc", text)
        self.assertNotIn("PRESDOCU doc", text)
        self.assertEqual(len(seen), 8)


class Prompt(unittest.TestCase):
    def test_reports_empty_sources_apart_from_failed(self):
        evidence = [{"source": "FRED", "status": "ok", "lines": ["fred a"]},
                    {"source": "FRED", "status": "empty", "lines": ["fred b"]},
                    {"source": "Hacker News", "status": "empty", "lines": ["hn"]},
                    {"source": "arXiv", "status": "failed", "lines": ["arxiv down"]}]
        prompt = build_prompt(SIGNALS[0], "2026-04", evidence)
        self.assertIn("Sources that worked but found nothing: Hacker News.", prompt)
        self.assertIn("Sources unavailable: arXiv.", prompt)
        self.assertLess(prompt.index("Sources unavailable"), prompt.index("Evidence:"))


def good_doc():
    from overall import overall_for
    o = overall_for(["unclear"])
    return {"schema": 1, "sample": False, "period": "month", "signals": [{"id": "policy"}],
            "overall": {"period": "2026-04", **o}, "overall_by_period": {"2026-04": o}, "entries": [{
        "signal": "policy", "period": "2026-04", "status": "unclear", "justification": "Mixed.", "confidence": 2,
        "sources": [{"title": "t", "url": "https://www.federalregister.gov/d/1"}], "provider": "anthropic",
        "model": "m", "run": "backfill", "classified_at": "2026-10-09T00:00:00Z"}]}


class Overall(unittest.TestCase):
    def test_margin_of_two(self):
        from overall import overall_for
        for statuses, want in (
            (["accelerating"] * 3 + ["stabilizing", "unclear"], "accelerating"),
            (["stabilizing"] * 2 + ["unclear"] * 3, "stabilizing"),
            (["accelerating"] * 2 + ["stabilizing", "unclear", "unclear"], "unclear"),  # lead of 1
            (["accelerating", "stabilizing"] + ["unclear"] * 3, "unclear"),
            (["accelerating"] * 5, "accelerating"),
        ):
            self.assertEqual(overall_for(statuses)["status"], want, statuses)
        self.assertEqual(overall_for(["accelerating"] * 3 + ["stabilizing", "unclear"])["justification"],
                         "3 accelerating, 1 stabilizing, 1 unclear: accelerating leads by 2.")

    def test_no_change_counts_for_neither_side_and_is_a_reading(self):
        from overall import overall_by_period, overall_for
        o = overall_for(["accelerating", "accelerating", "stabilizing", "unclear", "no_change"])
        self.assertEqual(o["status"], "unclear")
        self.assertEqual(o["justification"], "2 accelerating, 1 stabilizing, 1 unclear, 1 no change: accelerating leads by 1, short of the 2 needed.")
        self.assertEqual(overall_for(["accelerating"] * 3 + ["no_change"] * 2)["status"], "accelerating")
        entries = [entry(i, "2026-04", "no_change") for i in ("policy", "labor")]
        self.assertIsNotNone(overall_by_period(entries, ["policy", "labor"])["2026-04"])

    def test_needs_all_signals(self):
        from overall import newest, overall_by_period
        entries = [entry("policy", "2026-04", "accelerating"), entry("labor", "2026-04", "accelerating"),
                   entry("policy", "2026-05", "accelerating")]
        history = overall_by_period(entries, ["policy", "labor"])
        self.assertEqual(history["2026-04"]["status"], "accelerating")
        self.assertIsNone(history["2026-05"])
        self.assertIsNone(newest(history))  # the newest month is incomplete

    FROZEN = {  # statuses (policy, labor, technology, opinion, economy) copied from the 2026-04..11 readings
        "2026-04": "asaaa", "2026-05": "usuaa", "2026-06": "asaua", "2026-07": "usuaa",
        "2026-08": "usuaa", "2026-09": "usaua", "2026-10": "usuua", "2026-11": "usuaa"}

    def test_frozen_readings(self):
        from overall import overall_by_period
        ids = ("policy", "labor", "technology", "opinion", "economy")
        word = {"a": "accelerating", "s": "stabilizing", "u": "unclear"}
        entries = [entry(i, p, word[c]) for p, code in self.FROZEN.items() for i, c in zip(ids, code)]
        history = overall_by_period(entries, ids)
        self.assertEqual({p: o["status"] for p, o in history.items()}, {
            "2026-04": "accelerating", "2026-05": "unclear", "2026-06": "accelerating", "2026-07": "unclear",
            "2026-08": "unclear", "2026-09": "unclear", "2026-10": "unclear", "2026-11": "unclear"})

    def test_live_data_is_consistent(self):
        import json
        from pathlib import Path
        from overall import newest, overall_by_period
        from run import load_config
        doc = json.loads((Path(__file__).resolve().parents[1] / "data" / "signals.json").read_text())
        history = overall_by_period(doc["entries"], [s["id"] for s in load_config()["signals"]])
        self.assertEqual(doc["overall_by_period"], history)
        self.assertEqual(doc["overall"], newest(history))

    def test_check_data_catches_stale_overall(self):
        doc = good_doc()
        doc["overall_by_period"] = {"2026-04": None}
        self.assertIn("overall_by_period", " ".join(problems(doc)))

    def test_overall_only_flag_calls_nothing(self):
        import json, tempfile
        from pathlib import Path
        import run
        tmp = Path(tempfile.mkdtemp()) / "signals.json"
        tmp.write_text(json.dumps({"entries": [entry(i, "2026-04", "accelerating") for i in
                                               ("policy", "labor", "technology", "opinion", "economy")]}))
        saved, run.DATA = run.DATA, tmp
        try:
            self.assertEqual(run.main(["--overall-only"]), 0)
        finally:
            run.DATA = saved
        self.assertEqual(json.loads(tmp.read_text())["overall"]["status"], "accelerating")


class Ollama(unittest.TestCase):
    def call(self, content, **reply):
        import io, json
        from unittest import mock
        from classify_signals import classify
        sent = {}

        def fake_urlopen(request, timeout):
            sent.update(json.loads(request.data))
            body = {"model": "qwen2.5:7b", "done_reason": "stop", "prompt_eval_count": 1500, "message": {"content": content}}
            return io.BytesIO(json.dumps({**body, **reply}).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            return classify({"provider": "ollama", "model": "qwen2.5:7b", "max_tokens": 100}, "prompt"), sent

    def test_sends_schema_and_validates_reply(self):
        import json
        from classify_signals import SCHEMA
        (result, model), sent = self.call(json.dumps({"status": "unclear", "justification": "Thin evidence.", "confidence": 2}))
        self.assertEqual(sent["format"], SCHEMA)
        self.assertEqual(sent["options"]["num_predict"], 100)
        self.assertEqual((result["status"], model), ("unclear", "qwen2.5:7b"))

    def test_rejects_bad_replies(self):
        import json
        good = json.dumps({"status": "unclear", "justification": "x", "confidence": 2})
        for content, reply in ((json.dumps({"status": "bogus", "justification": "x", "confidence": 2}), {}),
                               ("not json", {}),
                               (good, {"done_reason": "length"}),
                               (good, {"prompt_eval_count": 8150})):
            with self.assertRaises((ValueError, RuntimeError)):
                self.call(content, **reply)


class OpenAICompatible(unittest.TestCase):
    def call(self, message, finish="stop", env=None, **llm_extra):
        import io, json, os
        from unittest import mock
        from classify_signals import classify
        sent = {}

        def fake_urlopen(request, timeout):
            sent.update(url=request.full_url, auth=request.get_header("Authorization"), body=json.loads(request.data))
            reply = {"model": "gpt-x", "choices": [{"finish_reason": finish, "message": message}]}
            return io.BytesIO(json.dumps(reply).encode())

        llm = {"provider": "openai", "model": "gpt-x", "base_url": "https://api.groq.com/openai/v1/", "max_tokens": 4000, **llm_extra}
        with mock.patch("urllib.request.urlopen", fake_urlopen), mock.patch.dict(os.environ, {"LLM_API_KEY": "k"} if env is None else env, clear=True):
            return classify(llm, "prompt"), sent

    def test_sends_schema_key_and_base_url(self):
        import json
        from classify_signals import SCHEMA
        good = {"content": json.dumps({"status": "stabilizing", "justification": "Fewer filings.", "confidence": 3})}
        (result, model), sent = self.call(good)
        self.assertEqual(sent["url"], "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(sent["auth"], "Bearer k")
        self.assertEqual(sent["body"]["response_format"]["json_schema"]["schema"], SCHEMA)
        self.assertEqual(sent["body"]["max_completion_tokens"], 4000)
        self.assertNotIn("reasoning_effort", sent["body"])
        self.assertEqual((result["status"], model), ("stabilizing", "gpt-x"))
        _, sent = self.call(good, effort="low")
        self.assertEqual(sent["body"]["reasoning_effort"], "low")

    def test_never_sends_the_anthropic_key(self):
        import json
        good = {"content": json.dumps({"status": "unclear", "justification": "x", "confidence": 2})}
        with self.assertRaisesRegex(RuntimeError, "LLM_API_KEY"):
            self.call(good, env={"ANTHROPIC_API_KEY": "secret"})

    def test_rejects_bad_replies_and_missing_key(self):
        import json
        good = {"content": json.dumps({"status": "unclear", "justification": "x", "confidence": 2})}
        for kwargs in ({"message": {"content": None, "refusal": "no"}}, {"message": good, "finish": "length"},
                       {"message": {"content": json.dumps({"status": "bogus", "justification": "x", "confidence": 2})}},
                       {"message": good, "env": {}}, {"message": good, "base_url": None}):
            with self.assertRaises((ValueError, RuntimeError)):
                self.call(**kwargs)


class ProviderConfig(unittest.TestCase):
    def test_anthropic_reads_only_its_own_key(self):
        import os
        from unittest import mock
        from classify_signals import classify
        llm = {"provider": "anthropic", "model": "m", "effort": "low", "max_tokens": 10}
        with mock.patch.dict(os.environ, {"LLM_API_KEY": "other"}, clear=True), self.assertRaisesRegex(RuntimeError, "ANTHROPIC_API_KEY"):
            classify(llm, "prompt")

    def test_openai_uses_the_given_system_schema_and_check(self):
        import os
        from unittest import mock
        import classify_signals
        llm = {"provider": "openai", "model": "m", "max_tokens": 10, "base_url": "https://x.example/v1"}
        reply = {"choices": [{"message": {"content": '{"a": 1}'}, "finish_reason": "stop"}], "model": "m"}
        with mock.patch.dict(os.environ, {"LLM_API_KEY": "k"}, clear=True), mock.patch.object(classify_signals, "_post_json", return_value=reply) as post:
            result = classify_signals.classify(llm, "p", "SYS", {"type": "object"}, lambda r: {"checked": r})
        self.assertEqual(result, ({"checked": {"a": 1}}, "m"))
        body = post.call_args[0][1]
        self.assertEqual(body["messages"][0]["content"], "SYS")
        self.assertEqual(body["response_format"]["json_schema"]["schema"], {"type": "object"})

    def test_base_url_comes_from_config(self):
        import os
        from unittest import mock
        import run
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(run.load_config()["llm"]["base_url"], "https://api.openai.com/v1")
        with mock.patch.dict(os.environ, {"SIGNALS_LLM_BASE_URL": "https://api.groq.com/openai/v1"}, clear=True):
            self.assertEqual(run.load_config()["llm"]["base_url"], "https://api.groq.com/openai/v1")


class CheckData(unittest.TestCase):
    def test_good_document_passes(self):
        self.assertEqual(problems(good_doc()), [])
        doc = good_doc()
        doc["entries"][0]["status"] = "no_change"
        from overall import overall_for
        o = overall_for(["no_change"])
        doc["overall"], doc["overall_by_period"] = {"period": "2026-04", **o}, {"2026-04": o}
        self.assertEqual(problems(doc), [])

    def test_catches_bad_data(self):
        doc = good_doc()
        doc["entries"][0].update(period="2026-13", status="up", sources=[{"url": "http://evil.example"}])
        doc["entries"].append(dict(doc["entries"][0]))
        found = " ".join(problems(doc))
        for needle in ("bad period", "bad status", "allowed host", "duplicate"):
            self.assertIn(needle, found)

    def test_total_failure_and_sample_fail(self):
        doc = good_doc()
        doc.update(sample=True, entries=[])
        found = " ".join(problems(doc))
        self.assertIn("sample", found)
        self.assertIn("no entries", found)


class ExitCodes(unittest.TestCase):
    def run_with(self, collect, classify=None):
        import tempfile
        from pathlib import Path

        import run
        tmp = Path(tempfile.mkdtemp())
        saved = run.DATA, run.EVIDENCE, run.collect, run.classify
        run.DATA, run.EVIDENCE, run.collect = tmp / "signals.json", tmp / "evidence", collect
        run.classify = classify or (lambda llm, prompt: ({"status": "unclear", "justification": "Mixed.", "confidence": 2}, "m"))
        try:
            return run.main(["--period", "2026-04"])
        finally:
            run.DATA, run.EVIDENCE, run.collect, run.classify = saved

    def test_one_signal_without_data_is_partial(self):
        ok = {"source": "FRED", "status": "ok", "lines": ["x"], "links": []}
        bad = {"source": "GDELT", "status": "failed", "lines": ["x"], "links": []}
        self.assertEqual(self.run_with(lambda s, p: [bad] if s["id"] == "opinion" else [ok]), 3)

    def test_all_good_is_zero_and_all_failed_is_four(self):
        ok = {"source": "FRED", "status": "ok", "lines": ["x"], "links": []}
        bad = {"source": "GDELT", "status": "failed", "lines": ["x"], "links": []}
        self.assertEqual(self.run_with(lambda s, p: [ok]), 0)
        self.assertEqual(self.run_with(lambda s, p: [bad]), 4)


class EvidenceKept(unittest.TestCase):
    def test_failed_rerun_keeps_old_evidence_and_success_replaces_it(self):
        import json
        import tempfile
        from pathlib import Path

        import run
        tmp = Path(tempfile.mkdtemp())
        ok = {"source": "FRED", "status": "ok", "lines": ["new"], "links": []}
        good = lambda llm, prompt: ({"status": "unclear", "justification": "Mixed.", "confidence": 2}, "m")  # noqa: E731

        def boom(llm, prompt):
            raise RuntimeError("down")

        saved = run.DATA, run.EVIDENCE, run.collect, run.classify
        run.DATA, run.EVIDENCE, run.collect = tmp / "signals.json", tmp / "evidence", lambda s, p: [ok]
        try:
            run.EVIDENCE.mkdir()
            (run.EVIDENCE / "2026-04.json").write_text(json.dumps({"policy": "OLD", "labor": "OLD"}))
            run.classify = boom
            self.assertEqual(run.main(["--period", "2026-04"]), 4)
            self.assertEqual(set(json.loads((run.EVIDENCE / "2026-04.json").read_text()).values()), {"OLD"})
            run.classify = good
            self.assertEqual(run.main(["--period", "2026-04"]), 0)
            self.assertNotIn("OLD", json.loads((run.EVIDENCE / "2026-04.json").read_text()).values())
        finally:
            run.DATA, run.EVIDENCE, run.collect, run.classify = saved


class Summary(unittest.TestCase):
    def test_no_data_signals_are_not_listed_as_classified(self):
        from run import summary
        text = summary(["2026-09"], 0, [], {}, [("2026-09", "policy")])
        self.assertIn("No reading", text)
        self.assertNotIn("classified without them", text)


class Weeks(unittest.TestCase):
    def test_week_math(self):
        from datetime import date
        from weekly import last_complete_week
        self.assertEqual(bounds("2026-W43"), (date(2026, 10, 19), date(2026, 10, 25)))
        self.assertEqual(prev_period("2027-W01"), "2026-W53")
        self.assertEqual(prev_period("2026-05"), "2026-04")
        self.assertEqual(last_complete_week(date(2026, 10, 26)), "2026-W43")  # Monday
        self.assertEqual(last_complete_week(date(2026, 10, 25)), "2026-W42")  # Sunday: that week is not over

    def test_week_rejects_bad_input(self):
        from weekly import week
        self.assertEqual(week("2026-W53"), "2026-W53")
        for bad in ("2025-W53", "2026-W00", "2026-43", None):
            with self.assertRaises(Exception):
                week(bad)

    def test_week_skips_monthly_sources(self):
        signal = {"fred": [{"id": "UNRATE", "name": "u"}], "epoch_models": True}
        self.assertEqual(collect(signal, "2026-W43"), [])  # no FRED or Epoch request for a week

    def test_period_avg_for_a_week(self):
        pts = [{"date": "20261018T000000Z", "value": 9}, {"date": "20261019T000000Z", "value": 1.0}, {"date": "20261025T120000Z", "value": 3.0}]
        self.assertEqual(_period_avg(pts, "2026-W43"), 2.0)


def weekly_doc():
    return {"schema": 1, "window": {"week": "2026-W43", "start": "2026-10-19", "end": "2026-10-25"},
            "comparison": {"week": "2026-W42", "start": "2026-10-12", "end": "2026-10-18"},
            "published": "2026-10-26T14:00:00Z", "provider": "anthropic", "model": "m", "signals": [
                {"id": "policy", "name": "Policy", "state": "developments", "failed_sources": [], "developments": [
                    {"summary": "A rule.", "sources": [{"title": "t", "url": "https://www.federalregister.gov/d/1"}]}]},
                {"id": "labor", "name": "Labor", "state": "none", "failed_sources": ["GDELT"], "developments": []}]}


class Weekly(unittest.TestCase):
    def run_with(self, collect, classify):
        import json
        import tempfile
        from pathlib import Path

        import weekly
        tmp = Path(tempfile.mkdtemp())
        saved = weekly.WEEKLY, weekly.EVIDENCE, weekly.collect, weekly.classify
        weekly.WEEKLY, weekly.EVIDENCE, weekly.collect, weekly.classify = tmp / "weekly.json", tmp / "evidence", collect, classify
        try:
            code = weekly.main(["--week", "2026-W43"])
            return code, json.loads(weekly.WEEKLY.read_text()) if weekly.WEEKLY.exists() else None
        finally:
            weekly.WEEKLY, weekly.EVIDENCE, weekly.collect, weekly.classify = saved

    def test_states_links_and_format(self):
        fr = {"source": "Federal Register", "status": "ok", "lines": ["x"], "links": [{"title": "Rule", "url": "https://www.federalregister.gov/d/1"}]}
        bad = {"source": "GDELT", "status": "failed", "lines": ["x"], "links": []}
        prompts = []

        def classify(llm, prompt, system, schema, check):
            prompts.append(prompt)
            if "Signal: Policy" in prompt:
                return check({"developments": [{"summary": " A rule. ", "sources": [1, 1]}]}), "m"
            if "Signal: Technology" in prompt:
                return check({"developments": [{"summary": "x", "sources": [2]}]}), "m"  # no link 2
            return check({"developments": []}), "m"

        code, doc = self.run_with(lambda s, p: [bad] if s["id"] == "opinion" else [fr, bad], classify)
        self.assertEqual(code, 3)
        states = {s["id"]: s["state"] for s in doc["signals"]}
        self.assertEqual(states, {"policy": "developments", "labor": "none", "technology": "failed", "opinion": "no_data", "economy": "none"})
        self.assertEqual(doc["signals"][0]["developments"], [{"summary": "A rule.", "sources": [fr["links"][0]]}])
        self.assertEqual(doc["signals"][1]["failed_sources"], ["GDELT"])
        self.assertEqual((doc["window"]["start"], doc["comparison"]["end"]), ("2026-10-19", "2026-10-18"))
        self.assertIn("Week: 2026-10-19 to 2026-10-25. The week before: 2026-10-12 to 2026-10-18.", prompts[0])
        self.assertIn("[1] Rule", prompts[0])
        self.assertEqual(weekly_problems(doc), [])

    def test_nothing_summarized_writes_nothing(self):
        bad = {"source": "GDELT", "status": "failed", "lines": ["x"], "links": []}
        self.assertEqual(self.run_with(lambda s, p: [bad], None), (4, None))

    def test_check_data_catches_bad_weekly(self):
        self.assertEqual(weekly_problems(weekly_doc()), [])
        doc = weekly_doc()
        doc["window"]["start"] = "2026-10-20"
        doc["signals"][0]["developments"][0]["sources"] = [{"url": "https://evil.example/x"}]
        doc["signals"][1]["state"] = "developments"
        found = " ".join(weekly_problems(doc))
        for needle in ("window is not one ISO week", "allowed host", "does not match"):
            self.assertIn(needle, found)


class WorkflowPreflight(unittest.TestCase):
    """Exercise the workflow preflight shell without GitHub access."""

    @classmethod
    def setUpClass(cls):
        from pathlib import Path
        cls.root = Path(__file__).resolve().parents[1]
        cls.workflows = [(cls.root / ".github/workflows" / f).read_text() for f in ("update_signals.yml", "update_weekly.yml")]

    def step(self, workflow, name):
        import re
        start = workflow.index("      - name: " + name + "\n")
        rest = workflow[start:]
        return re.split(r"(?=^      - (?:name:|uses:))", rest, flags=re.M)[1]


    def test_preflight_reports_missing_names_without_values(self):
        for workflow in self.workflows:
            self.check_preflight(self.step(workflow, "Check App configuration"))

    def check_preflight(self, preflight):
        import os
        import subprocess
        import textwrap
        self.assertIn("SIGNALS_APP_CLIENT_ID: ${{ vars.SIGNALS_APP_CLIENT_ID }}", preflight)
        self.assertIn("SIGNALS_APP_PRIVATE_KEY: ${{ secrets.SIGNALS_APP_PRIVATE_KEY }}", preflight)
        script = textwrap.dedent(preflight.split("        run: |\n", 1)[1])
        names = ("SIGNALS_APP_CLIENT_ID", "SIGNALS_APP_PRIVATE_KEY")
        for client, key in (("", ""), ("client-sentinel", ""), ("", "pem-sentinel"),
                            ("client-sentinel", "pem-sentinel")):
            with self.subTest(client=bool(client), key=bool(key)):
                result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script],
                                        env={**os.environ, **dict(zip(names, (client, key)))},
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, int(not client or not key))
                output = result.stdout + result.stderr
                for name, value in zip(names, (client, key)):
                    self.assertEqual(name in output, not bool(value))
                self.assertNotIn("client-sentinel", output)
                self.assertNotIn("pem-sentinel", output)

if __name__ == "__main__":
    unittest.main()
