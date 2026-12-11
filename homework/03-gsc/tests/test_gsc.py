"""Offline acceptance checks; fixture values are not actual site statistics."""
from pathlib import Path
import contextlib
import io
import json
import socket
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from openpyxl import load_workbook

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL))
import gsc_client as client
import run as cli
import authorize as auth
from exporter import to_excel


def row(key="fixture", dimensions=1, clicks=2, impressions=20):
    return {"keys": [key] * dimensions, "clicks": clicks, "impressions": impressions,
            "ctr": clicks / impressions if impressions else 0.0, "position": 6.123}


class Acceptance(unittest.TestCase):
    def setUp(self):
        blocker = patch.object(socket.socket, "connect", side_effect=AssertionError("Network forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)
        root = SKILL.parents[1] / "tmp" / "gsc_2026-11-23"
        root.mkdir(parents=True, exist_ok=True)
        self.folder = Path(tempfile.mkdtemp(prefix="test_", dir=root))

    def test_limit_is_sent_upstream_not_only_applied_to_output(self):
        service, metadata = Mock(), {}
        with patch.object(client, "_query", return_value={"rows": [row(str(i)) for i in range(20)]}) as query:
            rows = client.fetch_report(service, "sc-domain:example.test", "2026-10-01", "2026-10-28", ["query"], limit=20, metadata=metadata)
        self.assertEqual(len(rows), 20)
        self.assertEqual(query.call_count, 1)
        self.assertEqual(query.call_args.args[2]["rowLimit"], 20)
        self.assertEqual(query.call_args.args[2]["type"], "web")
        self.assertEqual(query.call_args.args[2]["dataState"], "final")
        self.assertTrue(metadata["limit_reached"])

    def test_pagination_final_request_uses_remaining_limit(self):
        with patch.object(client, "PAGE_SIZE", 2), patch.object(client, "_query", side_effect=[
            {"rows": [row("a"), row("b")]}, {"rows": [row("c")]}
        ]) as query:
            rows = client.fetch_report(Mock(), "fixture", "2026-10-01", "2026-10-28", ["query"], limit=3)
        self.assertEqual(len(rows), 3)
        self.assertEqual([(c.args[2]["startRow"], c.args[2]["rowLimit"]) for c in query.call_args_list], [(0, 2), (2, 1)])

    def test_repeated_page_stops_instead_of_infinite_fetch(self):
        with patch.object(client, "PAGE_SIZE", 1), patch.object(client, "_query", return_value={"rows": [row()]}):
            with self.assertRaisesRegex(client.GSCError, "повторяет"):
                client.fetch_report(Mock(), "fixture", "2026-10-01", "2026-10-28", ["query"])

    def test_missing_rows_is_valid_empty_but_wrong_shape_is_error(self):
        with patch.object(client, "_query", return_value={}):
            self.assertEqual(client.fetch_report(Mock(), "fixture", "2026-10-01", "2026-10-28", ["query"]), [])
        for payload in ({"rows": None}, {"rows": [row(dimensions=2)]}, {"rows": [{"keys": ["a"]}]}):
            with self.subTest(payload=payload), patch.object(client, "_query", return_value=payload):
                with self.assertRaises(client.GSCError):
                    client.fetch_report(Mock(), "fixture", "2026-10-01", "2026-10-28", ["query"], limit=20)

    def test_http_failures_do_not_expose_raw_error_or_become_empty(self):
        for code in (401, 403, 404, 429):
            error = RuntimeError("SECRET_FIXTURE_DO_NOT_PRINT")
            error.resp = Mock(status=code)
            with self.subTest(code=code), self.assertRaises(client.GSCError) as raised:
                client._execute(Mock(execute=Mock(side_effect=error)))
            self.assertIn(str(code), str(raised.exception))
            self.assertNotIn("SECRET_FIXTURE", str(raised.exception))

    def test_report_failure_is_separate_from_valid_empty(self):
        metadata = {}
        def query(_service, _site, body):
            if body["dimensions"] == ["date"]:
                raise client.GSCError("HTTP 403: fixture")
            return {"rows": [row(dimensions=0)]} if body["dimensions"] == [] else {}
        with patch.object(client, "authenticate", return_value=Mock()), patch.object(client, "_query", side_effect=query), patch.object(client, "get_sitemaps", return_value=[]):
            reports = client.get_all_reports("fixture", "2026-10-01", "2026-10-28", self.folder, limit=20, metadata=metadata)
        self.assertEqual(reports["Динамика"], [])
        self.assertEqual(metadata["reports"]["Динамика"]["status"], "error")
        self.assertEqual(metadata["reports"]["Запросы"]["status"], "empty")
        summary = {r["Показатель"]: r["Значение"] for r in cli.build_summary(reports, "fixture", "start", "end", metadata)}
        self.assertEqual(summary["Клики за период"], 2)

    def test_failed_totals_are_unknown_not_zero(self):
        metadata = {"reports": {"Итоги API": {"status": "error"}}, "totals": None}
        summary = {r["Показатель"]: r["Значение"] for r in cli.build_summary({"Динамика": [row()]}, "fixture", "start", "end", metadata)}
        self.assertEqual(summary["Клики за период"], "не получено")

    def test_all_failed_reports_do_not_create_successful_workbook(self):
        output = self.folder / "failed.xlsx"
        def fail(*_args, **kwargs):
            kwargs["metadata"]["reports"] = {"Итоги API": {"status": "error", "reason": "fixture"}}
            return {}
        with patch.object(sys, "argv", ["run.py", "--site", "sc-domain:example.test", "--start", "2026-10-01", "--end", "2026-10-28", "--output", str(output)]), patch.object(cli, "get_all_reports", side_effect=fail), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(), 1)
        self.assertFalse(output.exists())

    def test_partial_workbook_is_marked_and_saved_with_json(self):
        output = self.folder / "partial.xlsx"
        def partial(*_args, **kwargs):
            kwargs["metadata"].update({"reports": {"Итоги API": {"status": "ok", "rows": 1},
                "Запросы": {"status": "error", "reason": "HTTP 403"}},
                "totals": row(dimensions=0)})
            return {"Запросы": []}
        with patch.object(sys, "argv", ["run.py", "--site", "sc-domain:example.test", "--start", "2026-10-01", "--end", "2026-10-28", "--output", str(output)]), patch.object(cli, "get_all_reports", side_effect=partial), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(), 2)
        saved = json.loads(output.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertFalse(saved["complete_run"])
        book = load_workbook(output, read_only=True)
        self.assertIn("Статус выгрузки", book.sheetnames)
        book.close()

    def test_invalid_dates_and_existing_output_stop_before_access(self):
        output = self.folder / "existing.xlsx"
        output.write_bytes(b"existing result")
        cases = [
            ["--start", "2026-10-28", "--end", "2026-10-01"],
            ["--start", "2026-10-01", "--end", "2026-10-28", "--limit", "0"],
            ["--start", "2026-10-01", "--end", "2026-10-28", "--output", str(output)],
        ]
        for args in cases:
            with self.subTest(args=args), patch.object(sys, "argv", ["run.py", "--site", "sc-domain:example.test"] + args), patch.object(cli, "get_all_reports", side_effect=AssertionError("Must stop before access")), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    cli.main()
            self.assertEqual(raised.exception.code, 2)
        self.assertEqual(output.read_bytes(), b"existing result")

    def test_missing_credentials_stop_without_network(self):
        with self.assertRaisesRegex(client.GSCError, "Нет доступа"):
            client.authenticate(self.folder)

    def test_links_do_not_start_browser_or_use_api(self):
        with patch.object(sys, "argv", ["run.py", "--site", "sc-domain:example.test", "--links"]), patch.object(cli, "authenticate", side_effect=AssertionError("Must not authenticate")), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.main()

    def test_export_preserves_empty_columns_ctr_fraction_and_literal_queries(self):
        output = self.folder / "format.xlsx"
        to_excel({"Запросы": [{"query": "=1+1", "clicks": 2, "impressions": 20, "ctr": 0.1, "position": 6.123}], "Страницы": []}, output)
        book = load_workbook(output, read_only=False, data_only=False)
        self.assertEqual(book["Запросы"]["A2"].value, "=1+1")
        self.assertEqual(book["Запросы"]["A2"].data_type, "s")
        self.assertEqual(book["Запросы"]["D2"].value, 0.1)
        self.assertEqual(book["Запросы"]["D2"].number_format, "0.0%")
        self.assertEqual(book["Страницы"]["A1"].value, "page")
        book.close()

    def test_authorization_default_is_dry_and_reports_no_secrets(self):
        stream = io.StringIO()
        with patch.object(sys, "argv", ["authorize.py"]), patch.object(auth, "CLIENT_SECRET", self.folder / "client_secret.json"), patch.object(auth, "TOKEN", self.folder / "token.json"), patch.object(auth, "CONFIG_DIR", self.folder), contextlib.redirect_stdout(stream):
            self.assertEqual(auth.main(), 0)
        self.assertEqual(json.loads(stream.getvalue())["network_requests"], 0)
        self.assertFalse(json.loads(stream.getvalue())["browser_opened"])

    def test_authorization_rejects_wrong_client_and_non_google_endpoints(self):
        path = self.folder / "client_secret.json"
        for payload in ({"web": {}}, {"installed": {"client_id": "fixture", "client_secret": "fixture", "auth_uri": "https://example.test/auth"}}):
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(client.GSCError):
                auth.desktop_config(path)

    def test_authorization_preserves_existing_token(self):
        token = self.folder / "token.json"
        token.write_text("fixture existing", encoding="utf-8")
        with patch.object(sys, "argv", ["authorize.py", "--connect"]), patch.object(auth, "TOKEN", token), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(auth.main(), 1)
        self.assertEqual(token.read_text(encoding="utf-8"), "fixture existing")

    def test_installed_sdk_builds_readonly_service_offline(self):
        token = self.folder / "token.json"
        token.write_text(json.dumps({"token": "offline-fixture", "refresh_token": "offline-refresh",
            "token_uri": "https://oauth2.googleapis.com/token", "client_id": "offline-client",
            "client_secret": "offline-secret", "expiry": "2099-01-01T00:00:00Z"}), encoding="utf-8")
        service = client.authenticate(self.folder)
        self.assertEqual(client.SCOPES, ["https://www.googleapis.com/auth/webmasters.readonly"])
        self.assertIn("googleapis.com", service._baseUrl)
        self.assertEqual(service._http.http.timeout, 30)
        request = service.searchanalytics().query(siteUrl="sc-domain:example.test",
            body={"startDate": "2026-10-01", "endDate": "2026-10-28"})
        self.assertEqual(request.method, "POST")
        service.close()

    def test_installed_oauth_sdk_can_generate_pkce_without_network(self):
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow = InstalledAppFlow.from_client_config({"installed": {"client_id": "fixture.apps.googleusercontent.com",
            "client_secret": "fixture", "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": ["http://localhost"]}},
            client.SCOPES, autogenerate_code_verifier=True)
        flow.redirect_uri = "http://127.0.0.1:12345/"
        url, _state = flow.authorization_url(access_type="offline", prompt="consent")
        self.assertIn("code_challenge=", url)
        self.assertIn("code_challenge_method=S256", url)
        self.assertTrue(flow.code_verifier)

    def test_login_wait_is_configurable_and_timeout_saves_no_token(self):
        config = self.folder / "client_secret.json"
        token = self.folder / "token.json"
        config.write_text(json.dumps({"installed": {"client_id": "fixture.apps.googleusercontent.com",
            "client_secret": "fixture", "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token"}}), encoding="utf-8")
        for args, expected in (([], 600), (["--timeout", "900", "--no-browser"], 900)):
            flow = Mock()
            flow.run_local_server.side_effect = TimeoutError("PRIVATE_FIXTURE_MUST_NOT_BE_PRINTED")
            stream = io.StringIO()
            with self.subTest(expected=expected), patch.object(sys, "argv", ["authorize.py", "--connect", *args]), patch.object(auth, "CLIENT_SECRET", config), patch.object(auth, "TOKEN", token), patch("google_auth_oauthlib.flow.InstalledAppFlow.from_client_config", return_value=flow), contextlib.redirect_stdout(stream):
                self.assertEqual(auth.main(), 1)
            self.assertEqual(flow.run_local_server.call_args.kwargs["timeout_seconds"], expected)
            self.assertEqual(flow.run_local_server.call_args.kwargs["open_browser"], "--no-browser" not in args)
            self.assertNotIn("PRIVATE_FIXTURE", stream.getvalue())
            self.assertFalse(token.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
