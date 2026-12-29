"""Run with: python pipeline/test_pipeline.py"""

import os
import tempfile
import unittest

# run.main() and weekly.main() start the source cache; keep it out of the repository during tests.
os.environ["SIGNALS_CACHE_DIR"] = tempfile.mkdtemp()

from check_data import problems, weekly_problems
from classify_signals import build_prompt, validate
from fetch_sources import allowed, bounds, collect, epoch_research_use, federal_register, lmarena, month_bounds, prev_month, prev_period, safe, wikipedia
from run import last_complete_month, merge, month, months

SIGNALS = [{"id": i, "name": i, "accelerating": "a", "slowing": "s"} for i in ("policy", "labor")]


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
        self.assertEqual(validate({"status": "slowing", "justification": " ok ", "confidence": 3})["justification"], "ok")

    def test_rejects_bad(self):
        for bad in ({"status": "up", "justification": "x", "confidence": 3},
                    {"status": "unclear", "justification": "x", "confidence": 9},
                    {"status": "unclear", "justification": " ", "confidence": 2}):
            with self.assertRaises(ValueError):
                validate(bad)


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


class LaborSeries(unittest.TestCase):
    def setUp(self):
        import fetch_sources
        self.f = fetch_sources
        for fn in (fetch_sources._indeed_download, fetch_sources._eurostat_rows, fetch_sources._ilo_youth_rows):
            fn.cache_clear()

    def patched(self, body_for):
        from unittest import mock
        return mock.patch("fetch_sources.get", lambda url, **kw: body_for(url))

    def test_indeed_monthly_averages_mark_a_partial_month(self):
        rows = ["date,jobcountry,indeed_job_postings_index,variable,display_name",
                "2026-10-01,US,80,total postings,Software Development", "2026-10-31,US,82,total postings,Software Development",
                "2026-10-31,US,10,new postings,Software Development", "2026-10-31,US,50,total postings,Nursing",
                "2026-11-03,US,84,total postings,Software Development", "2026-12-02,US,99,total postings,Software Development"]
        seen = []
        with self.patched(lambda url: seen.append(url) or "\n".join(rows)):
            out = self.f.indeed({"country": "US", "sector": "Software Development"}, "2026-11")
            self.f.indeed({"country": "US", "sector": "Nursing"}, "2026-11")
        self.assertEqual(len(seen), 1)  # one download per file, whatever the number of sectors
        self.assertTrue(seen[0].endswith("/US/job_postings_by_sector_US.csv"))
        self.assertEqual(out["status"], "ok")
        self.assertIn("2026-10: 81, 2026-11: 84 (the last month runs only through 2026-11-03)", out["lines"][0])
        self.assertNotIn("99", out["lines"][0])  # after the period

    def test_indeed_country_total_reads_the_aggregate_file(self):
        rows = ["date,jobcountry,indeed_job_postings_index_SA,indeed_job_postings_index_NSA,variable",
                "2026-11-30,US,107.3,110,total postings", "2026-11-30,US,90,95,new postings"]
        seen = []
        with self.patched(lambda url: seen.append(url) or "\n".join(rows)):
            out = self.f.indeed({"country": "US"}, "2026-11")
        self.assertTrue(seen[0].endswith("/US/aggregate_job_postings_US.csv"))
        self.assertIn("US, all job postings", out["lines"][0])
        self.assertIn("2026-11: 107.3", out["lines"][0])
        self.assertNotIn("(the last month", out["lines"][0])

    def test_indeed_no_data_by_the_period_is_empty(self):
        rows = ["date,jobcountry,indeed_job_postings_index_SA,indeed_job_postings_index_NSA,variable", "2026-12-01,US,1,1,total postings"]
        with self.patched(lambda url: "\n".join(rows)):
            self.assertEqual(self.f.indeed({"country": "US"}, "2026-11")["status"], "empty")

    def eurostat_body(self, geo_size=1):
        import json
        return json.dumps({"id": ["geo", "time"], "size": [geo_size, 3],
                           "dimension": {"time": {"category": {"index": {"2026-09": 0, "2026-10": 1, "2026-11": 2}}}},
                           "value": {"0": 15.8, "2": 16.1}})

    def test_eurostat_keeps_months_up_to_the_period(self):
        series = {"dataset": "une_rt_m", "name": "EU youth", "filters": {"geo": "EU27_2020"}}
        with self.patched(lambda url: self.eurostat_body()):
            out = self.f.eurostat(series, "2026-10")
        self.assertEqual(out["lines"], ["Eurostat, EU youth. Observations by month: 2026-09: 15.8"])
        self.assertEqual(out["links"][0]["url"], "https://ec.europa.eu/eurostat/databrowser/view/une_rt_m/default/table")

    def test_eurostat_filters_that_match_several_series_fail(self):
        series = {"dataset": "une_rt_m", "name": "EU youth", "filters": {}}
        with self.patched(lambda url: self.eurostat_body(geo_size=2)):
            self.assertEqual(self.f.safe("Eurostat", self.f.eurostat, series, "2026-10")["status"], "failed")

    def test_ilostat_one_line_per_country_and_missing_country(self):
        rows = ["ref_area,source,indicator,sex,classif1,time,obs_value",
                "CAN,x,UNE,SEX_T,Y15-24,2026M11,13.42", "CAN,x,UNE,SEX_T,Y15-24,2026M10,13.7", "CAN,x,UNE,SEX_T,Y15-24,2026M12,9"]
        seen = []
        countries = [{"country": "CAN", "name": "Canada"}, {"country": "JPN", "name": "Japan"}]
        with self.patched(lambda url: seen.append(url) or "\n".join(rows)):
            out = self.f.ilostat_youth(countries, "2026-11")
        self.assertIn("ref_area=CAN%2BJPN", seen[0])
        self.assertTrue(out["lines"][0].endswith("Canada: 2026-10: 13.7, 2026-11: 13.4"))
        self.assertTrue(out["lines"][1].endswith("Japan: no observations by 2026-11."))
        self.assertEqual(out["status"], "ok")

    def test_weeks_skip_the_monthly_labor_series(self):
        from unittest import mock
        signal = {"indeed": [{"country": "US"}], "eurostat": [{"dataset": "d", "name": "n", "filters": {}}],
                  "ilostat_youth": [{"country": "CAN", "name": "Canada"}]}
        with mock.patch("fetch_sources.get", side_effect=AssertionError("fetched")):
            self.assertEqual(self.f.collect(signal, "2026-W43"), [])

    def test_shared_hosts_allow_only_the_sources_paths(self):
        for url in ("https://github.com/hiring-lab/job_postings_tracker",
                    "https://ec.europa.eu/eurostat/databrowser/view/une_rt_m/default/table", "https://ilostat.ilo.org/data/"):
            self.assertTrue(allowed({"url": url}), url)
        for url in ("https://github.com/someone/else", "https://ec.europa.eu/commission/x", "http://ilostat.ilo.org/data/"):
            self.assertFalse(allowed({"url": url}), url)
        from check_data import bad_link
        self.assertTrue(bad_link({"url": "https://github.com/someone/else"}))
        self.assertFalse(bad_link({"url": "https://github.com/hiring-lab/job_postings_tracker"}))

    def test_a_failed_indeed_file_is_fetched_once_and_others_continue(self):
        import json
        calls = []

        def body(url):
            calls.append(url)
            if "hiring-lab" in url:
                raise OSError("down")
            return self.eurostat_body()

        signal = {"indeed": [{"country": "US", "sector": "Software Development"}, {"country": "US", "sector": "Customer Service"}],
                  "eurostat": [{"dataset": "une_rt_m", "name": "EU youth", "filters": {"geo": "EU27_2020"}}]}
        with self.patched(body):
            parts = self.f.collect(signal, "2026-11")
        self.assertEqual([p["status"] for p in parts], ["failed", "failed", "ok"])
        self.assertEqual(sum("hiring-lab" in u for u in calls), 1)

    def test_indeed_says_when_the_period_has_no_data_yet(self):
        rows = ["date,jobcountry,indeed_job_postings_index_SA,indeed_job_postings_index_NSA,variable", "2026-11-20,US,100,100,total postings"]
        with self.patched(lambda url: "\n".join(rows)):
            line = self.f.indeed({"country": "US"}, "2026-12")["lines"][0]
        self.assertIn("(no data yet for 2026-12; the data run through 2026-11-20)", line)

    def test_eurostat_dense_list_values(self):
        import json
        body = json.dumps({"id": ["geo", "time"], "size": [1, 3],
                           "dimension": {"time": {"category": {"index": {"2026-09": 0, "2026-10": 1, "2026-11": 2}}}},
                           "value": [15.8, None, 16.1]})
        with self.patched(lambda url: body):
            out = self.f.eurostat({"dataset": "d", "name": "n", "filters": {}}, "2026-11")
        self.assertIn("2026-09: 15.8, 2026-11: 16.1", out["lines"][0])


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
    o = {**overall_for(["unclear"]), "seconds": 900, "change_seconds": 0}
    return {"schema": 1, "sample": False, "period": "month", "signals": [{"id": "policy", "name": "Policy"}],
            "overall": {"period": "2026-04", **o}, "overall_by_period": {"2026-04": o},
            "share": "AI Singularity Signals · Apr 2026\n15m to midnight\nhttps://ai-signals.langd0n.com/?m=2026-04", "entries": [{
        "signal": "policy", "period": "2026-04", "status": "unclear", "justification": "Mixed.", "confidence": 2,
        "sources": [{"title": "t", "url": "https://www.federalregister.gov/d/1"}], "provider": "anthropic",
        "model": "m", "run": "backfill", "classified_at": "2026-10-09T00:00:00Z"}]}


class Overall(unittest.TestCase):
    def test_margin_of_two(self):
        from overall import overall_for
        for statuses, want in (
            (["accelerating"] * 3 + ["slowing", "unclear"], "accelerating"),
            (["slowing"] * 2 + ["unclear"] * 3, "slowing"),
            (["accelerating"] * 2 + ["slowing", "unclear", "unclear"], "unclear"),  # lead of 1
            (["accelerating", "slowing"] + ["unclear"] * 3, "unclear"),
            (["accelerating"] * 5, "accelerating"),
        ):
            self.assertEqual(overall_for(statuses)["status"], want, statuses)
        self.assertEqual(overall_for(["accelerating"] * 3 + ["slowing", "unclear"])["justification"],
                         "3 accelerating, 1 slowing, 1 unclear: accelerating leads by 2.")

    def test_no_change_counts_for_neither_side_and_is_a_reading(self):
        from overall import overall_by_period, overall_for
        o = overall_for(["accelerating", "accelerating", "slowing", "unclear", "no_change"])
        self.assertEqual(o["status"], "unclear")
        self.assertEqual(o["justification"], "2 accelerating, 1 slowing, 1 unclear, 1 no change: accelerating leads by 1, short of the 2 needed.")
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
        word = {"a": "accelerating", "s": "slowing", "u": "unclear"}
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

    def test_clock_is_cumulative(self):
        from overall import START_SECONDS, STEP_SECONDS, clock_text, overall_by_period
        ids = ("policy", "labor", "technology", "opinion", "economy")
        word = {"a": "accelerating", "s": "slowing", "u": "unclear", "n": "no_change"}
        months = {"2026-04": "aaauu", "2026-05": "uuunn", "2026-06": "sssau"}
        entries = [entry(i, p, word[c]) for p, code in months.items() for i, c in zip(ids, code)]
        entries.append(entry("policy", "2026-07", "accelerating"))  # incomplete month: no reading, no move
        history = overall_by_period(entries, ids)
        self.assertEqual([history[p]["seconds"] for p in months],
                         [START_SECONDS - 3 * STEP_SECONDS, START_SECONDS - 3 * STEP_SECONDS, START_SECONDS - STEP_SECONDS])
        self.assertEqual([history[p]["change_seconds"] for p in months], [-3 * STEP_SECONDS, 0, 2 * STEP_SECONDS])
        self.assertIsNone(history["2026-07"])
        self.assertEqual([clock_text(x) for x in (396, 900, 14, 0)], ["6m 36s", "15m", "14s", "0s"])

    def test_site_pace_matches_pipeline(self):
        """The dotted pace hand in site/app.js repeats the clock constants; keep them in step with overall.py."""
        import re
        from overall import MARGIN, START_SECONDS, STEP_SECONDS
        from pathlib import Path
        js = (Path(__file__).resolve().parents[1] / "site" / "app.js").read_text()
        const = lambda name: re.search(rf"const {name} = (\S+);", js).group(1).strip('"')
        self.assertEqual(int(const("CLOCK_START_SECONDS")), START_SECONDS)
        self.assertEqual(int(const("PACE_SECONDS_PER_MONTH")), MARGIN * STEP_SECONDS)
        from overall import START_PERIOD
        self.assertEqual(const("CLOCK_START_PERIOD"), START_PERIOD)

    def test_clock_stops_at_midnight(self):
        from overall import START_SECONDS, STEP_SECONDS, overall_by_period
        ids = ("policy", "labor", "technology", "opinion", "economy")
        n = START_SECONDS // (5 * STEP_SECONDS) + 2
        entries = [entry(i, f"20{27 + m // 12}-{m % 12 + 1:02d}", "accelerating") for m in range(n) for i in ids]
        history = overall_by_period(entries, ids)
        self.assertEqual(history[max(history)]["seconds"], 0)
        self.assertEqual(history[max(history)]["change_seconds"], 0)

    def test_share_does_not_need_signal_names(self):
        doc = good_doc()
        del doc["signals"][0]["name"]
        self.assertEqual(problems(doc), [])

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
        self.assertEqual([x["id"] for x in json.loads(tmp.read_text())["signals"]], list(IDS))  # definitions come from config


IDS = ("policy", "labor", "technology", "opinion", "economy")
HN = "https://news.ycombinator.com/item?id=1"
EVIDENCE_2026_11 = {
    "policy": 'Signal: Policy\nMonth: 2026-11\n\nEvidence:\nFederal Register documents matching "artificial intelligence": 22 this month, 31 the month before.',
    "labor": ("Signal: Labor market\nMonth: 2026-11\n\nEvidence:\n"
              "FRED UNRATE, Unemployment rate (%). Observations by date: 2026-09-01: 4.1, 2026-10-01: 4.1, 2026-11-01: 4.0\n"
              "FRED ICSA, Initial jobless claims (weekly). Observations by date: 2026-11-21: 191000, 2026-11-28: 181000\n"
              "Relevant Hacker News stories matching 'AI layoffs' this month, 20+ points (headlines, not a measure of volume):\n"
              "- Gitbook Breached (165 points, 2026-11-03)"),
    "technology": "Signal: Technology\nMonth: 2026-11\n\nEvidence:\nEpoch AI notable models published: 5 this month, 8 the month before.",
    "opinion": ("Signal: Public opinion\nMonth: 2026-11\n\nEvidence:\nGDELT average tone of worldwide news coverage matching \"x\" "
                "(negative is more negative): -0.382 this month, 0.275 the month before."),
    "economy": "Signal: Economy\nMonth: 2026-11\n\nEvidence:\nFRED CES0500000003, Average hourly earnings, private (dollars). Observations by date: 2026-10-01: 38.02, 2026-11-01: 38.10",
}


def brief_doc():
    conf = {"policy": 2, "technology": 2}
    entries = [{"signal": i, "period": p, "status": "unclear", "confidence": conf.get(i, 4), "justification": "Mixed.",
                "sources": [{"title": "Gitbook Breached", "url": HN}] if i == "labor" else []}
               for i in IDS for p in ("2026-10", "2026-11")]
    return {"entries": entries, "overall_by_period": {}}


class Briefs(unittest.TestCase):
    """Briefs run from a small fixture, with the model mocked."""

    def setUp(self):
        import briefs
        from run import load_config
        self.briefs = briefs
        self.doc = brief_doc()
        self.config = load_config()
        self.ev = lambda p: EVIDENCE_2026_11 if p == "2026-11" else None
        self.calls, self.logs = [], []

    def run_build(self, reply):
        """reply(prompt, call_number) -> raw model output for a signal or monthly call."""
        saved = self.briefs.classify

        def fake(llm, prompt, system, schema, check):
            self.calls.append(prompt)
            return check(reply(prompt, len(self.calls))), "mock-model"
        self.briefs.classify = fake
        try:
            return self.briefs.build("2026-11", self.doc, self.config["signals"], self.config["llm"], (100, 200), self.ev, log=self.logs.append)
        finally:
            self.briefs.classify = saved

    def good(self, prompt, n):
        if prompt.startswith("Month:"):
            return {"headline": "A quiet month.", "month_paragraph": "Federal Register documents fell from 31 to 22.",
                    "signal_summaries": {i: "Mixed." for i in IDS}, "across_signals": "Labor and the economy pull apart.",
                    "watch_next": ["The December jobs report."]}
        if "Signal: Labor market" in prompt:
            return {"short_version": "Unemployment fell to 4.0.", "what_happened": "Claims were 181000.", "what_would_change": "A rise in layoffs."}
        return {"short_version": "The reading holds.", "what_happened": "Little changed.", "what_would_change": "A clear shift."}

    def test_six_calls_and_deterministic_parts(self):
        brief, any_text = self.run_build(self.good)
        self.assertEqual(len(self.calls), 6)
        self.assertTrue(any_text)
        self.assertEqual(self.logs, [])
        labor = brief["signals"]["labor"]
        self.assertEqual((labor["figures"][0]["label"], labor["figures"][0]["value"]), ("Unemployment rate (%)", 4.0))
        self.assertEqual(labor["chart"], "Unemployment rate (%)")
        self.assertEqual(labor["news"][0]["url"], HN)
        self.assertEqual({t["signal"] for t in brief["thin_evidence"]}, {"policy", "technology"})  # confidence <= 2

    def test_invented_number_is_retried_then_dropped(self):
        def bad(prompt, n):
            out = self.good(prompt, n)
            if "Signal: Labor market" in prompt:
                out["what_happened"] = "Unemployment fell to 3.7 percent."  # 3.7 is not in the evidence
            return out
        brief, _ = self.run_build(bad)
        labor = brief["signals"]["labor"]
        self.assertIsNone(labor["what_happened"])
        self.assertEqual(labor["short_version"], "Unemployment fell to 4.0.")
        self.assertEqual(len(self.calls), 7)  # one retry
        self.assertIn("3.7", " ".join(self.calls))  # the retry names the number
        self.assertTrue(any("labor" in m and "what_happened" in m for m in self.logs))

    def test_monthly_invented_number_is_dropped(self):
        def bad(prompt, n):
            out = self.good(prompt, n)
            if prompt.startswith("Month:"):
                out["signal_summaries"]["labor"] = "Claims fell 12 percent."
                out["watch_next"] = ["The December jobs report.", "A vote on 99 bills."]
            return out
        brief, _ = self.run_build(bad)
        m = brief["monthly"]
        self.assertNotIn("labor", m["signal_summaries"])
        self.assertEqual(m["watch_next"], ["The December jobs report."])
        self.assertEqual(m["headline"], "A quiet month.")
        self.assertEqual(len(self.calls), 7)

    def test_retry_can_succeed(self):
        def flaky(prompt, n):
            out = self.good(prompt, n)
            if n == 1:
                out["short_version"] = "Unemployment fell to 99."
            return out
        brief, _ = self.run_build(flaky)
        self.assertEqual(brief["signals"]["policy"]["short_version"], "The reading holds.")
        self.assertEqual(self.logs, [])

    def test_failed_calls_leave_a_brief_without_model_text(self):
        def boom(prompt, n):
            raise RuntimeError("down")
        brief, any_text = self.run_build(boom)
        self.assertFalse(any_text)
        self.assertIsNone(brief["monthly"])
        self.assertTrue(brief["signals"]["labor"]["figures"])

    def test_numbers(self):
        from briefs import numbers
        self.assertEqual(numbers("up 1,044 to $2.5T on 2026-11-04, 37.00"), {1044.0, 2.5, 2026.0, 11.0, 4.0, 37.0})
        self.assertEqual(numbers("tone -0.382 and 3-5"), {-0.382, 3.0, 5.0})
        self.assertEqual(self.briefs.ungrounded([("a", "fell 3"), ("b", "fell to -3")], "evidence: -3 and 4"), {"a": [3.0]})

    def test_grounding_ignores_date_parts_and_instructions(self):
        u = self.briefs.ungrounded
        prompt = "Gitbook Breached (165 points, 2026-11-03). Claims 181000."
        self.assertEqual(u([("a", "On November 3 claims rose.")], prompt), {"a": [3.0]})  # 3 is only a day in a date
        self.assertEqual(u([("a", "In November 2026, 165 points.")], prompt), {})  # a date's year counts
        self.assertEqual(u([("a", "On 2026-11-03.")], prompt), {})
        self.assertEqual(u([("a", "By 2026-11-30.")], prompt), {"a": ["2026-11-30"]})
        self.assertEqual(u([("a", "Toward AI 2027.")], prompt), {})
        self.assertEqual(u([("a", "Up 300 points.")], prompt), {"a": [300.0]})  # 300 is a limit in the instructions, not evidence

    def test_custom_prompt_schema_and_check_reach_every_provider(self):
        import os
        from unittest import mock
        import classify_signals as cs
        sent = []

        def fake_post(url, body, headers=None):
            sent.append(body)
            return {"model": "m", "choices": [{"message": {"content": '{"x": 1}'}, "finish_reason": "stop"}],
                    "message": {"content": '{"x": 1}'}, "done_reason": "stop"}
        schema = {"type": "object", "properties": {"x": {"type": "integer"}}}
        with mock.patch.object(cs, "_post_json", fake_post), mock.patch.dict(os.environ, {"LLM_API_KEY": "k"}):
            for provider in ("openai", "ollama"):
                llm = {"provider": provider, "model": "m", "max_tokens": 100, "effort": "low", "base_url": "https://x.example/v1"}
                out, _ = cs.classify(llm, "p", system="MY SYSTEM", schema=schema, check=lambda r: {"checked": r["x"]})
                self.assertEqual(out, {"checked": 1})
                self.assertEqual(sent[-1]["messages"][0]["content"], "MY SYSTEM")
                self.assertIn(schema, (sent[-1].get("format"), (sent[-1].get("response_format") or {}).get("json_schema", {}).get("schema")))

    def test_ai_2027_is_allowed(self):
        brief, _ = self.run_build(lambda prompt, n: {**self.good(prompt, n), **({} if prompt.startswith("Month:") else {"short_version": "Toward AI 2027."})})
        self.assertEqual(brief["signals"]["policy"]["short_version"], "Toward AI 2027.")
        self.assertEqual(self.logs, [])

    def run_main(self, classify):
        import json, tempfile
        from pathlib import Path
        b = self.briefs
        tmp = Path(tempfile.mkdtemp())
        (tmp / "evidence").mkdir()
        (tmp / "signals.json").write_text(json.dumps(self.doc))
        (tmp / "evidence" / "2026-11.json").write_text(json.dumps(EVIDENCE_2026_11))
        saved = b.DATA, b.EVIDENCE, b.BRIEFS, b.classify
        b.DATA, b.EVIDENCE, b.BRIEFS, b.classify = tmp / "signals.json", tmp / "evidence", tmp / "briefs", classify
        self.tmp = tmp
        return b, saved

    def test_main_without_a_working_model_exits_zero_and_writes_nothing(self):
        def no_key(*a, **k):
            raise RuntimeError("no API key")
        b, saved = self.run_main(no_key)
        try:
            self.assertEqual(b.main(["--period", "2026-11"]), 0)
        finally:
            b.DATA, b.EVIDENCE, b.BRIEFS, b.classify = saved
        self.assertFalse((self.tmp / "briefs").exists())

    def test_degraded_rerun_keeps_the_complete_brief(self):
        import json
        good = lambda llm, prompt, system, schema, check: (check(self.good(prompt, 0)), "m")  # noqa: E731
        b, saved = self.run_main(good)
        try:
            self.assertEqual(b.main(["--period", "2026-11"]), 0)
            path = b.BRIEFS / "2026-11.json"
            before = path.read_text()
            self.assertEqual(check_problems(json.loads(before)), [])
            only_signals = lambda llm, prompt, system, schema, check: (_ for _ in ()).throw(RuntimeError("x")) if prompt.startswith("Month:") else good(llm, prompt, system, schema, check)  # noqa: E731
            b.classify = only_signals
            self.assertEqual(b.main(["--period", "2026-11"]), 0)
            self.assertEqual(path.read_text(), before)
        finally:
            b.DATA, b.EVIDENCE, b.BRIEFS, b.classify = saved

    def test_check_data_validates_briefs(self):
        brief, _ = self.run_build(self.good)
        self.assertEqual(check_problems(brief), [])
        brief["signals"]["labor"]["news"][0]["url"] = "http://evil.example"
        brief["signals"]["labor"]["what_happened"] = 5
        brief["period"] = "2026-10"
        found = " ".join(check_problems(brief))
        for needle in ("allowed host", "not a string", "file name"):
            self.assertIn(needle, found)


def check_problems(brief):
    from check_data import brief_problems
    return brief_problems(brief, "2026-11", set(IDS))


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
        good = {"content": json.dumps({"status": "slowing", "justification": "Fewer filings.", "confidence": 3})}
        (result, model), sent = self.call(good)
        self.assertEqual(sent["url"], "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(sent["auth"], "Bearer k")
        self.assertEqual(sent["body"]["response_format"]["json_schema"]["schema"], SCHEMA)
        self.assertEqual(sent["body"]["max_completion_tokens"], 4000)
        self.assertNotIn("reasoning_effort", sent["body"])
        self.assertEqual((result["status"], model), ("slowing", "gpt-x"))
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
        o = {**overall_for(["no_change"]), "seconds": 900, "change_seconds": 0}
        doc["overall"], doc["overall_by_period"] = {"period": "2026-04", **o}, {"2026-04": o}
        doc["share"] = doc["share"].replace("⬜● Overall: unclear\n⬜● Policy", "⬜● Overall: unclear\n⬜= Policy")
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
        run.classify = classify or (lambda llm, prompt, **kw: ({"status": "unclear", "justification": "Mixed.", "confidence": 2, "sources": []}, "m"))
        try:
            return run.main(["--period", "2026-04"])
        finally:
            run.DATA, run.EVIDENCE, run.collect, run.classify = saved

    def test_one_signal_without_data_is_partial(self):
        ok = {"source": "FRED", "status": "ok", "lines": ["x"], "links": []}
        bad = {"source": "Pew Research", "status": "failed", "lines": ["x"], "links": []}
        self.assertEqual(self.run_with(lambda s, p, broad=(): [bad] if s["id"] == "opinion" else [ok]), 3)

    def test_all_good_is_zero_and_all_failed_is_four(self):
        ok = {"source": "FRED", "status": "ok", "lines": ["x"], "links": []}
        bad = {"source": "Pew Research", "status": "failed", "lines": ["x"], "links": []}
        self.assertEqual(self.run_with(lambda s, p, broad=(): [ok]), 0)
        self.assertEqual(self.run_with(lambda s, p, broad=(): [bad]), 4)


class EvidenceKept(unittest.TestCase):
    def test_failed_rerun_keeps_old_evidence_and_success_replaces_it(self):
        import json
        import tempfile
        from pathlib import Path

        import run
        tmp = Path(tempfile.mkdtemp())
        ok = {"source": "FRED", "status": "ok", "lines": ["new"], "links": []}
        good = lambda llm, prompt, **kw: ({"status": "unclear", "justification": "Mixed.", "confidence": 2, "sources": []}, "m")  # noqa: E731

        def boom(llm, prompt, **kw):
            raise RuntimeError("down")

        saved = run.DATA, run.EVIDENCE, run.collect, run.classify
        run.DATA, run.EVIDENCE, run.collect = tmp / "signals.json", tmp / "evidence", lambda s, p, broad=(): [ok]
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


def weekly_doc():
    return {"schema": 1, "window": {"week": "2026-W43", "start": "2026-10-19", "end": "2026-10-25"},
            "comparison": {"week": "2026-W42", "start": "2026-10-12", "end": "2026-10-18"},
            "published": "2026-10-26T14:00:00Z", "provider": "anthropic", "model": "m", "signals": [
                {"id": "policy", "name": "Policy", "state": "developments", "failed_sources": [], "developments": [
                    {"summary": "A rule.", "sources": [{"title": "t", "url": "https://www.federalregister.gov/d/1"}]}]},
                {"id": "labor", "name": "Labor", "state": "none", "failed_sources": ["Pew Research"], "developments": []}]}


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
        bad = {"source": "Pew Research", "status": "failed", "lines": ["x"], "links": []}
        prompts = []

        def classify(llm, prompt, system, schema, check):
            prompts.append(prompt)
            if "Signal: Policy" in prompt:
                return check({"developments": [{"summary": " A rule. ", "sources": [1, 1]}]}), "m"
            if "Signal: Technology" in prompt:
                return check({"developments": [{"summary": "x", "sources": [2]}]}), "m"  # no link 2
            return check({"developments": []}), "m"

        code, doc = self.run_with(lambda s, p, broad=(): [bad] if s["id"] == "opinion" else [fr, bad], classify)
        self.assertEqual(code, 3)
        states = {s["id"]: s["state"] for s in doc["signals"]}
        self.assertEqual(states, {"policy": "developments", "labor": "none", "technology": "failed", "opinion": "no_data", "economy": "none"})
        self.assertEqual(doc["signals"][0]["developments"], [{"summary": "A rule.", "sources": [fr["links"][0]]}])
        self.assertEqual(doc["signals"][1]["failed_sources"], ["Pew Research"])
        self.assertEqual((doc["window"]["start"], doc["comparison"]["end"]), ("2026-10-19", "2026-10-18"))
        self.assertIn("Week: 2026-10-19 to 2026-10-25. The week before: 2026-10-12 to 2026-10-18.", prompts[0])
        self.assertIn("[1] Rule", prompts[0])
        self.assertEqual(weekly_problems(doc), [])

    def test_nothing_summarized_writes_nothing(self):
        bad = {"source": "Pew Research", "status": "failed", "lines": ["x"], "links": []}
        self.assertEqual(self.run_with(lambda s, p, broad=(): [bad], None), (4, None))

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


class Share(unittest.TestCase):
    def test_share_text(self):
        from share import share_text
        signals = [{"id": "policy", "name": "Policy"}, {"id": "labor", "name": "Labor market"}, {"id": "economy", "name": "Economy"}]
        entries = [{"signal": "policy", "period": "2026-11", "status": "accelerating"},
                   {"signal": "labor", "period": "2026-11", "status": "no_change"},
                   {"signal": "economy", "period": "2026-10", "status": "slowing"}]
        text = share_text({"period": "2026-11", "status": "unclear", "justification": "x", "seconds": 630})
        self.assertEqual(text, "AI Singularity Signals · Nov 2026\n10m 30s to midnight\nhttps://ai-signals.langd0n.com/?m=2026-11")
        self.assertEqual(share_text({"period": "2026-11", "status": "unclear", "justification": "x"}).split("\n")[1], "Overall: unclear")
        self.assertIsNone(share_text(None))

    def test_pace_and_move(self):
        from overall import move_text, pace_seconds
        self.assertEqual([pace_seconds(p) for p in ("2025-04", "2026-11", "2027-11", "2027-12", "2030-01")], [872, 340, 4, 0, 0])
        self.assertEqual([move_text(c) for c in (0, -14, 28, -70)],
                         ["No move this month", "14 seconds closer this month", "28 seconds further this month", "1 minute 10 seconds closer this month"])

    def test_check_data_rejects_a_stale_share(self):
        import json
        from check_data import problems
        from pathlib import Path
        doc = json.loads((Path(__file__).resolve().parent.parent / "data" / "signals.json").read_text())
        self.assertEqual([p for p in problems(doc) if "share" in p], [])
        doc["share"] = "edited"
        self.assertTrue(any("share" in p for p in problems(doc)))


class SitePages(unittest.TestCase):
    def test_every_page_has_the_same_header_and_footer(self):
        """The pages copy one header and one footer; only the nav's aria-current may differ."""
        import re
        from pathlib import Path
        site = Path(__file__).resolve().parents[1] / "site"
        def block(html, tag):
            m = re.search(rf'<{tag} class="site-{tag}">.*?</{tag}>', html, re.S)
            self.assertIsNotNone(m, tag)
            return m.group(0).replace(' aria-current="page"', "")
        def block_raw(html):
            return re.search(r'<header class="site-header">.*?</header>', html, re.S).group(0)
        NAV = ("index.html", "about.html", "signals.html", "method.html")
        pages = sorted(p for p in site.glob("*.html") if p.name != "card.html")  # card.html is the clock image, not a page
        self.assertGreaterEqual(len(pages), 5)
        first = pages[0].read_text()
        for page in pages:
            html = page.read_text()
            for tag in ("header", "footer"):
                self.assertEqual(block(html, tag), block(first, tag), f"{page.name} {tag} differs from {pages[0].name}")
            # Each nav page marks its own link as current; pages outside the nav (the brief) mark none.
            current = re.findall(r'<a href="([^"]+)" aria-current="page">', block_raw(html))
            self.assertEqual(current, [page.name] if page.name in NAV else [], page.name)


class Feed(unittest.TestCase):
    def test_brief_paragraph_and_build_feed_use_the_brief(self):
        import json, tempfile
        from pathlib import Path
        from feed import brief_paragraph, build_feed
        from overall import overall_by_period
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.assertIsNone(brief_paragraph("2026-11", d))  # no file
            for bad in ("not json", json.dumps({"monthly": {}}), json.dumps({"monthly": {"month_paragraph": 3}}),
                        json.dumps({"monthly": {"month_paragraph": "  "}})):
                (d / "2026-11.json").write_text(bad)
                self.assertIsNone(brief_paragraph("2026-11", d), bad)
            (d / "2026-11.json").write_text(json.dumps({"monthly": {"month_paragraph": " A\x0b month. "}}))
            self.assertEqual(brief_paragraph("2026-11", d), "A month.")
            ids = ("policy",)
            entries = [{"signal": "policy", "period": "2026-11", "status": "accelerating", "classified_at": "2026-12-10T00:00:00Z"}]
            doc = {"signals": [{"id": "policy", "name": "Policy"}], "entries": entries, "overall_by_period": overall_by_period(entries, ids)}
            self.assertIn("A month.", build_feed(doc, d))
            self.assertNotIn("A month.", build_feed(doc, d / "none"))
            # A clock picture in the clock directory puts an <img> in that month's item.
            self.assertNotIn("&lt;img", build_feed(doc, d, d))
            (d / "clock-2026-11.png").write_bytes(b"png")
            self.assertIn("data/clock/clock-2026-11.png", build_feed(doc, d, d))

    def test_item_html_escapes_and_handles_gaps(self):
        from feed import item_html
        signals = [{"id": "policy", "name": "Policy & <rules>"}, {"id": "labor", "name": "Labor market"}]
        entries = [{"signal": "policy", "period": "2026-11", "status": "no_change"}]
        body = item_html("2026-11", {"status": "unclear", "justification": "a < b"}, entries, signals)
        self.assertNotIn("to midnight", body)  # no clock fields: no clock paragraph
        self.assertIn("<li>Policy &amp; &lt;rules&gt;: no change</li>", body)
        self.assertIn("<li>Labor market: no reading</li>", body)
        self.assertIn("Overall: unclear. a &lt; b", body)
        with_brief = item_html("2026-11", {"status": "unclear", "justification": "x"}, entries, signals, "The month <was> mixed.")
        self.assertIn("<p>The month &lt;was&gt; mixed.</p>", with_brief)
        self.assertNotIn("Overall:", with_brief)
        full = item_html("2026-11", {"status": "unclear", "justification": "x", "seconds": 396, "change_seconds": -14}, entries, signals)
        self.assertTrue(full.startswith("<p>6m 36s to midnight. AI 2027 pace: 5m 40s.<br>14 seconds closer this month.</p>"))
        pictured = item_html("2026-11", {"status": "unclear", "justification": "x", "seconds": 396}, entries, signals, image=True)
        self.assertTrue(pictured.startswith('<p><img src="https://ai-signals.langd0n.com/data/clock/clock-2026-11.png" '
                                            'alt="The clock for November 2026: 6m 36s to midnight" width="1200" height="630"></p>'))

    def test_feed_is_valid_and_matches_the_data(self):
        import json
        import xml.etree.ElementTree as ET
        from pathlib import Path
        from feed import build_feed
        root = Path(__file__).resolve().parent.parent / "data"
        doc = json.loads((root / "signals.json").read_text())
        xml = build_feed(doc)
        items = ET.fromstring(xml).findall("./channel/item")
        self.assertEqual(len(items), sum(1 for o in doc["overall_by_period"].values() if o))
        newest = max(p for p, o in doc["overall_by_period"].items() if o)
        self.assertIn(newest, items[0].find("link").text)
        self.assertIn("AI 2027 pace:", items[0].find("description").text)
        self.assertIn("to midnight", items[0].find("title").text)
        self.assertIn("<li>", items[0].find("description").text)
        self.assertEqual((root / "feed.xml").read_text(), xml)

RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Speech on AI and jobs</title><link><![CDATA[http://www.federalreserve.gov/a.htm]]></link><pubDate><![CDATA[Fri, 18 Dec 2026 16:00:00 GMT]]></pubDate></item>
<item><title>Interest rates</title><link>https://www.federalreserve.gov/b.htm</link><pubDate>Mon, 30 Nov 2026 10:00:00 GMT</pubDate></item>
</channel></rss>"""
ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Generative AI rules</title><link href="https://digital-strategy.ec.europa.eu/x"/><updated>2026-12-02T09:00:00Z</updated></entry>
</feed>"""


def pew_page(items):
    rows = "".join(f"<item><title>{t}</title><link>https://www.pewresearch.org/{i}</link><pubDate>{d}</pubDate></item>" for i, (t, d) in enumerate(items))
    return f"<rss><channel>{rows}</channel></rss>"


class SourceCache(unittest.TestCase):
    def setUp(self):
        import source_cache
        self.cache = source_cache
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        self.cache.stop()

    def test_off_by_default_and_reuse_only_when_asked(self):
        self.cache.stop()
        self.cache.save("https://x/1", "body")  # no cache: nothing written, nothing read
        self.assertIsNone(self.cache.load("https://x/1"))
        self.cache.start(self.dir)
        self.cache.save("https://x/1", "body")
        self.assertIsNone(self.cache.load("https://x/1"))  # a normal run fetches fresh
        self.cache.start(self.dir, reuse=True)
        self.assertEqual(self.cache.load("https://x/1"), "body")
        self.assertIsNone(self.cache.load("https://x/2"))

    def test_get_answers_from_the_cache_on_reuse(self):
        from unittest import mock

        import fetch_sources
        self.cache.start(self.dir)
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b"fresh"
            self.assertEqual(fetch_sources.get("https://example.org/a"), "fresh")
        self.cache.start(self.dir, reuse=True)
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("no fetch on reuse")):
            self.assertEqual(fetch_sources.get("https://example.org/a"), "fresh")

    def test_items_are_kept_once_per_url_oldest_first(self):
        self.cache.start(self.dir)
        self.cache.add_items("f", [{"date": "2026-12-02", "title": "b", "url": "u2"}])
        out = self.cache.add_items("f", [{"date": "2026-12-01", "title": "a", "url": "u1"}, {"date": "2026-12-02", "title": "b again", "url": "u2"}])
        self.assertEqual([(i["url"], i["title"]) for i in out], [("u1", "a"), ("u2", "b")])


class Broad(unittest.TestCase):
    def setUp(self):
        import broad_sources
        self.b = broad_sources
        self.b._collect_broad.cache_clear()
        self.b.refresh_stored.cache_clear()
        self.b._pew_page.cache_clear()

    def test_ai_titles(self):
        for title in ("AI and jobs", "Artificial intelligence act", "ChatGPT use", "Large language models in court", "Rules for A.I. firms", "OpenAI deal", "Deepfakes law"):
            self.assertTrue(self.b.is_ai(title), title)
        for title in ("Said Ai Weiwei", "Interest rates", "Paid leave"):
            self.assertFalse(self.b.is_ai(title), title)

    def test_rss_and_atom_items(self):
        rss = self.b._rss_items(RSS)
        self.assertEqual(rss[0], {"date": "2026-12-18", "title": "Speech on AI and jobs", "url": "https://www.federalreserve.gov/a.htm"})
        self.assertEqual(self.b._rss_items(ATOM)[0]["url"], "https://digital-strategy.ec.europa.eu/x")

    def test_pew_pages_back_to_the_period_and_keeps_ai_titles(self):
        from unittest import mock
        pages = {1: pew_page([("AI views", "Tue, 06 May 2025 10:00:00 GMT")]),
                 2: pew_page([("AI in April", "Thu, 03 Apr 2025 10:00:00 GMT"), ("Religion", "Wed, 02 Apr 2025 10:00:00 GMT")]),
                 3: pew_page([("Older", "Mon, 31 Mar 2025 10:00:00 GMT")])}
        asked = []

        def fake_get(url, **kw):
            n = int(url.rsplit("=", 1)[1]); asked.append(n)
            return pages[n]
        with mock.patch("broad_sources.get", fake_get):
            out = self.b.pew("2025-04")
        self.assertEqual(asked, [1, 2, 3])
        self.assertEqual(out["status"], "ok")
        self.assertEqual([l["title"] for l in out["links"]], ["Pew Research: AI in April"])

    def test_govuk_skips_people_and_non_ai_titles_and_reports_counts(self):
        import json
        from unittest import mock

        def fake_get(url, **kw):
            if "count=0" in url:
                return json.dumps({"total": 40, "results": []})
            return json.dumps({"total": 54, "results": [
                {"title": "AI assurance plan", "link": "/government/publications/ai", "public_timestamp": "2025-04-28T10:00:00Z", "format": "publication"},
                {"title": "Dr Someone AI", "link": "/government/people/x", "public_timestamp": "2025-04-02T10:00:00Z", "format": "person"},
                {"title": "Bus timetables", "link": "/government/news/bus", "public_timestamp": "2025-04-03T10:00:00Z", "format": "news_article"}]})
        with mock.patch("broad_sources.get", fake_get):
            out = self.b.govuk("2025-04")
        self.assertEqual([l["url"] for l in out["links"]], ["https://www.gov.uk/government/publications/ai"])
        self.assertIn("54 pages this month, 40 the month before", " ".join(out["lines"]))

    def test_stored_feed_counts_from_its_month_and_reads_the_store(self):
        import source_cache
        from unittest import mock
        source_cache.start(tempfile.mkdtemp())
        try:
            source_cache.add_items("fed", [{"date": "2026-11-12", "title": "AI and inequality", "url": "https://www.federalreserve.gov/old.htm"}])
            config = [{"id": "fed", "from": "2026-11"}]
            with mock.patch("broad_sources.get", lambda url, **kw: RSS):
                nov = self.b.collect_broad("2026-11", config)
                dec = self.b.collect_broad("2026-12", config)
                self.assertEqual(self.b.collect_broad("2026-10", config), [])  # before "from": not counted
                self.assertEqual(self.b.collect_broad("2026-W45", config)[0]["source"], "Federal Reserve")  # a week in November counts
        finally:
            source_cache.stop()
        self.assertEqual([l["url"] for l in nov[0]["links"]], ["https://www.federalreserve.gov/old.htm"])  # only the store has it now
        self.assertEqual([l["url"] for l in dec[0]["links"]], ["https://www.federalreserve.gov/a.htm"])  # the non-AI item is not kept
        self.assertTrue(nov[0]["broad"])

    def test_stored_items_count_when_the_feed_cannot_be_fetched(self):
        import source_cache
        from unittest import mock
        source_cache.start(tempfile.mkdtemp())

        def down(url, **kw):
            raise TimeoutError
        try:
            source_cache.add_items("fed", [{"date": "2026-11-12", "title": "AI and inequality", "url": "https://www.federalreserve.gov/old.htm"}])
            with mock.patch("broad_sources.get", down):
                nov = self.b.stored_feed("fed", "2026-11")
                self.b.refresh_stored.cache_clear()
                with self.assertRaises(RuntimeError):
                    self.b.stored_feed("fed", "2026-12")  # nothing stored for December and no fetch: the source failed
        finally:
            source_cache.stop()
        self.assertEqual(nov["status"], "ok")

    def test_pew_page_past_the_end_and_repeated_items(self):
        import urllib.error
        from unittest import mock
        page = pew_page([("AI in April", "Thu, 03 Apr 2025 10:00:00 GMT")])

        def fake_get(url, **kw):
            n = int(url.rsplit("=", 1)[1])
            if n == 3:
                raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
            return page  # the same item on pages 1 and 2
        with mock.patch("broad_sources.get", fake_get):
            with self.assertRaises(RuntimeError):  # the feed ended before April 2025 was reached
                self.b.pew("2025-04")
        page2 = pew_page([("AI in April", "Thu, 03 Apr 2025 10:00:00 GMT"), ("Older", "Mon, 31 Mar 2025 10:00:00 GMT")])
        with mock.patch("broad_sources.get", lambda url, **kw: page2):
            self.b._pew_page.cache_clear()
            out = self.b.pew("2025-04")
        self.assertEqual(len(out["links"]), 1)  # the item repeated on pages 1 and 2 is listed once

    def test_fetched_once_per_period_and_shared_by_every_signal(self):
        from unittest import mock
        calls = []

        def fake_get(url, **kw):
            calls.append(url)
            return RSS
        with mock.patch("broad_sources.get", fake_get):
            a = collect({}, "2026-12", [{"id": "fed", "from": "2026-01"}])
            b = collect({}, "2026-12", [{"id": "fed", "from": "2026-01"}])
        self.assertEqual(len(calls), 1)
        self.assertEqual(a, b)
        a[0]["links"].append("x")  # each signal gets its own copy
        self.assertNotEqual(a, b)

    def test_prompt_puts_broad_sources_under_their_heading(self):
        own = {"source": "FRED", "status": "ok", "lines": ["own line"], "links": []}
        broad = {"source": "GOV.UK", "status": "ok", "lines": ["broad line"], "links": [], "broad": True}
        text = build_prompt(SIGNALS[0], "2026-11", [broad, own], [{"title": "T", "url": "u"}])
        self.assertLess(text.index("own line"), text.index("Broad sources"))
        self.assertLess(text.index("Broad sources"), text.index("broad line"))
        self.assertIn("[1] T", text)


class Citations(unittest.TestCase):
    def test_checker_swaps_numbers_for_links(self):
        from classify_signals import checker
        links = [{"title": str(i), "url": f"https://www.gov.uk/{i}"} for i in range(1, 9)]
        good = {"status": "unclear", "justification": "Mixed.", "confidence": 2}
        out = checker(links)({**good, "sources": [2, 2, 1, 3, 4, 5, 6, 7]})
        self.assertEqual([l["title"] for l in out["sources"]], ["2", "1", "3", "4", "5", "6"])  # deduplicated, at most 6
        self.assertEqual(checker(links)({**good, "sources": []})["sources"], [])
        self.assertEqual([l["title"] for l in checker(links)({**good, "sources": [9, 0, "1", 3]})["sources"]], ["3"])  # bad numbers dropped
        with self.assertRaises(ValueError):
            checker(links)({**good, "sources": None})

    def run_main(self, evidence, cited):
        import json
        from pathlib import Path

        import run
        tmp = Path(tempfile.mkdtemp())
        saved = run.DATA, run.EVIDENCE, run.collect, run.classify

        def classify(llm, prompt, check):
            return check({"status": "unclear", "justification": "Mixed.", "confidence": 2, "sources": cited}), "m"
        run.DATA, run.EVIDENCE, run.collect, run.classify = tmp / "signals.json", tmp / "evidence", lambda s, p, broad=(): evidence, classify
        try:
            code = run.main(["--period", "2026-04"])
            doc = json.loads(run.DATA.read_text()) if run.DATA.exists() else None
            return code, doc
        finally:
            run.DATA, run.EVIDENCE, run.collect, run.classify = saved

    def test_entries_keep_the_cited_links_or_the_own_sources_first_links(self):
        own = {"source": "FRED", "status": "ok", "lines": ["x"], "links": [{"title": "FRED", "url": "https://fred.stlouisfed.org/series/UNRATE"}]}
        broad = {"source": "GOV.UK", "status": "ok", "lines": ["y"], "broad": True, "links": [{"title": "GOV.UK: AI", "url": "https://www.gov.uk/ai"}]}
        _, doc = self.run_main([own, broad], [2])
        self.assertEqual(doc["entries"][0]["sources"], [broad["links"][0]])
        _, doc = self.run_main([own, broad], [])
        self.assertEqual(doc["entries"][0]["sources"], [own["links"][0]])  # nothing cited: own sources only, never the broad pool

    def test_broad_sources_alone_are_no_reading(self):
        bad = {"source": "FRED", "status": "failed", "lines": ["x"], "links": []}
        broad = {"source": "GOV.UK", "status": "ok", "lines": ["y"], "broad": True, "links": []}
        self.assertEqual(self.run_main([bad, broad], [])[0], 4)


if __name__ == "__main__":
    unittest.main()
