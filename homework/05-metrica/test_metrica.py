import contextlib
from datetime import date
import io
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from openpyxl import load_workbook
import metrica_client as c
import run
from exporter import to_excel


def reply(rows, totals=None, **metadata):
    return Mock(status_code=200, json=lambda: {
        "data": rows, "totals": [0] if totals is None else totals, **metadata})


def record(value):
    return {"dimensions": [{"name": str(value)}], "metrics": [value]}


class MetricaTests(unittest.TestCase):
    def setUp(self):
        c.configure("2026-11-20", days=28, limit=2)

    def test_limit_is_sent_to_provider_and_sampling_is_retained(self):
        with patch.object(c.requests, "get", return_value=reply(
                [record(1), record(2)], total_rows=20, sampled=True, sample_share=0.4)) as get:
            rows = c._stat_all("fake-test-token", {"metrics": "ym:s:visits",
                               "dimensions": "ym:s:startURL", "date1": "2026-10-24",
                               "date2": "2026-11-20"})
        self.assertEqual(len(rows), 2)
        self.assertEqual(get.call_args.kwargs["params"]["limit"], 2)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        self.assertFalse(c._LAST_COMPLETE)
        self.assertEqual(c.export_metadata()["api_calls"][0]["sample_share"], 0.4)

    def test_unexpected_schema_is_not_empty_data(self):
        with patch.object(c.requests, "get", return_value=Mock(
                status_code=200, json=lambda: {})), self.assertRaises(RuntimeError):
            c._stat("test", {"metrics": "ym:s:visits"})

    def test_http_error_does_not_print_raw_sensitive_body(self):
        with patch.object(c.requests, "get", return_value=Mock(
                status_code=403, text="do-not-print-token")):
            with self.assertRaises(RuntimeError) as error:
                c._stat("test", {"metrics": "ym:s:visits"})
        self.assertNotIn("do-not-print", str(error.exception))

    def test_repeated_page_is_not_an_infinite_loop(self):
        c.configure("2026-11-20", days=28, limit=5)
        with patch.object(c, "PAGE", 1), patch.object(c.requests, "get",
             return_value=reply([record(1)], total_rows=10)), self.assertRaises(RuntimeError):
            c._stat_all("test", {"metrics": "ym:s:visits", "dimensions": "ym:s:startURL"})

    def test_common_range_is_explicit_and_month_is_cut_at_end_date(self):
        calls = []
        def fake(token, params):
            calls.append(params)
            return {"totals": [10, 5]}
        with patch.object(c, "_stat_all", return_value=[]) as rows, \
             patch.object(c, "_stat", side_effect=fake):
            c.get_visits_by_url("123", "test", days=28)
            params = rows.call_args.args[1]
            self.assertEqual((params["date1"], params["date2"]), ("2026-10-24", "2026-11-20"))
            trend = c.get_monthly_trend("123", "test", months=2)
        self.assertEqual(trend[-1]["date2"], "2026-11-20")
        self.assertEqual(trend[0]["date1"], "2026-10-01")

    def test_previous_period_has_same_inclusive_length(self):
        with patch.object(c, "_period_totals", side_effect=[
                {"metric": 4}, {"metric": 2}]) as totals:
            c.get_summary("123", "test", days=28)
        current = totals.call_args_list[0].args[2:]
        previous = totals.call_args_list[1].args[2:]
        self.assertEqual(current, ("2026-10-24", "2026-11-20"))
        self.assertEqual(previous, ("2026-09-26", "2026-10-23"))

    def test_missing_limited_session_row_is_unknown_not_zero(self):
        with patch.object(c, "_visits_by_url", side_effect=[
                ({"url": 10}, True), ({}, False), ({}, True)]):
            row = c.get_session_length_by_url("123", "test")[0]
        self.assertIsNone(row["over_1min"])
        self.assertIsNone(row["share_1min_%"])
        self.assertEqual(row["over_3min"], 0)
        self.assertEqual(row["share_3min_%"], 0)

    def test_zero_base_is_labeled_unavailable(self):
        with patch.object(c, "_period_totals", side_effect=[
                {"metric": 4}, {"metric": 0}]):
            row = c.get_summary("123", "test", days=28)[0]
        self.assertIsNone(row["Δ %"])
        self.assertEqual(row["Тренд"], "нет базы сравнения")

    def test_empty_reports_keep_headers(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "empty.xlsx"
            to_excel({"По URL": [], "Цели": [], "Параметры": []}, p)
            wb = load_workbook(p, read_only=True)
            self.assertEqual(next(wb["По URL"].values)[0], "url")
            self.assertEqual(next(wb["Цели"].values)[0], "date")
            wb.close()

    def test_missing_credentials_stop_before_network(self):
        with tempfile.TemporaryDirectory() as td, patch.object(c.requests, "get") as net:
            argv = ["run.py", "--counter-id", "123", "--days", "28", "--end-date",
                    "2026-11-20", "--output", str(Path(td) / "new.xlsx")]
            with patch("sys.argv", argv), patch.object(run, "ENV_PATH", Path(td) / ".env"), \
                 self.assertRaises(SystemExit):
                run.main()
            net.assert_not_called()

    def test_existing_result_is_preserved(self):
        with tempfile.TemporaryDirectory() as td, patch.object(c.requests, "get") as net, \
             contextlib.redirect_stderr(io.StringIO()):
            p = Path(td) / "old.xlsx"
            p.write_bytes(b"keep")
            argv = ["run.py", "--counter-id", "123", "--end-date", "2026-11-20", "--output", str(p)]
            with patch("sys.argv", argv), self.assertRaises(SystemExit):
                run.main()
            net.assert_not_called()
            self.assertEqual(p.read_bytes(), b"keep")

    def test_orchestrator_exports_valid_json_and_empty_headers(self):
        def fake_get(url, **kwargs):
            count = len(kwargs["params"]["metrics"].split(","))
            return reply([], totals=[0] * count, total_rows=0, sampled=False)
        with tempfile.TemporaryDirectory() as td, \
             patch.object(c.requests, "get", side_effect=fake_get), \
             patch.object(run, "load_env", return_value={"YANDEX_METRICA_TOKEN": "fake-unit-test"}), \
             contextlib.redirect_stdout(io.StringIO()):
            out = Path(td) / "test.xlsx"
            argv = ["run.py", "--counter-id", "123", "--end-date", "2026-11-20",
                    "--days", "28", "--months", "1", "--limit", "2", "--output", str(out)]
            with patch("sys.argv", argv):
                run.main()
            import json
            result = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(len(result["metadata"]["api_calls"]), 14)
            wb = load_workbook(out, read_only=True)
            self.assertEqual(len(wb.sheetnames), 10)
            self.assertEqual(next(wb["По URL"].values)[0], "url")
            wb.close()


if __name__ == "__main__":
    unittest.main()
