import contextlib
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from analyzer import analyze_engine
from robots import Robots
from sitemap import load_sitemap, parse_map
from sources import norm, gsc_snapshot, index_status
import webmaster_checker as wm
import run

URL = "https://example.ru/a/"
META = {"start_date": "2026-10-24", "end_date": "2026-11-20"}


class EvidenceTests(unittest.TestCase):
    def test_different_addresses_do_not_collapse(self):
        variants = [URL, URL + "?p=1", URL + "?p=2",
                    "http://example.ru/a/", "https://www.example.ru/a/",
                    "https://example.ru/a"]
        self.assertEqual(len({norm(x) for x in variants}), len(variants))
        self.assertEqual(norm(URL + "#part"), URL)
        with self.assertRaises(ValueError):
            norm("https://user:password@example.ru/")

    def test_historical_impression_does_not_establish_current_index(self):
        row = analyze_engine("google", [URL], {URL: {}}, META)[0]
        self.assertEqual(row["был_показ_в_периоде"], "да")
        self.assertEqual(row["статус_индексации"], "Не установлено")

    def test_absence_from_samples_does_not_become_negative(self):
        for engine in ("google", "yandex"):
            row = analyze_engine(engine, [URL], {}, META)[0]
            self.assertEqual(row["статус_индексации"], "Не установлено")

    def test_yandex_presence_has_correct_source_label(self):
        row = analyze_engine("yandex", [URL], {URL: {}}, {})[0]
        self.assertEqual(row["статус_индексации"], "В списке Яндекса «в поиске»")
        self.assertNotIn("запрос", row["источник_статуса"])

    def test_partial_sitemap_is_not_a_negative_membership(self):
        row = analyze_engine("yandex", [URL], {}, {}, sitemap_set=set(),
                             sitemap_complete=False)[0]
        self.assertEqual(row["в_sitemap"], "не найден в неполной карте")
        self.assertNotIn("сирота", row["следующее_действие"])

    def test_robots_block_does_not_erase_positive_index_evidence(self):
        robots = Robots("User-agent: Yandex\nDisallow: /", "Yandex")
        row = analyze_engine("yandex", [URL], {URL: {}}, {}, robots=robots)[0]
        self.assertEqual(row["robots"], "запрещён обход")
        self.assertEqual(row["статус_индексации"], "В списке Яндекса «в поиске»")

    def test_unknown_robots_and_distinct_search_agents(self):
        self.assertIsNone(Robots().allowed(URL))
        text = "User-agent: Googlebot\nDisallow: /a/\nUser-agent: Yandex\nAllow: /a/"
        self.assertFalse(Robots(text, "Googlebot").allowed(URL))
        self.assertTrue(Robots(text, "Yandex").allowed(URL))

    def test_empty_specific_robots_group_does_not_fall_back_to_star(self):
        text = "User-agent: *\nDisallow: /\nUser-agent: Googlebot\nDisallow:"
        self.assertTrue(Robots(text, "Googlebot").allowed(URL))
        self.assertFalse(Robots(text, "Yandex").allowed(URL))

    def test_xml_entities_images_and_gzip(self):
        xml = b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:i="https://image"><url><loc>https://example.ru/a/?x=1&amp;y=2</loc><i:image><i:loc>https://cdn.example.ru/a.jpg</i:loc></i:image></url></urlset>'
        for data in (xml, gzip.compress(xml)):
            kind, urls = parse_map(data)
            self.assertEqual(kind, "urlset")
            self.assertEqual(urls, ["https://example.ru/a/?x=1&y=2"])

    def test_missing_child_map_marks_source_incomplete(self):
        index = b'<sitemapindex><sitemap><loc>https://example.ru/child.xml</loc></sitemap></sitemapindex>'
        with patch("sitemap.fetch_public", side_effect=[index, ValueError("unavailable")]):
            urls, meta = load_sitemap("https://example.ru/sitemap.xml", "example.ru")
        self.assertEqual(urls, set())
        self.assertFalse(meta["complete"])
        self.assertTrue(meta["errors"])

    def test_inspection_enums_and_failure(self):
        for verdict, expected in (("PASS", "В индексе по данным Google"),
                                  ("FAIL", "Не в индексе по данным Google"),
                                  ("NEUTRAL", "Не в индексе по данным Google"),
                                  ("VERDICT_UNSPECIFIED", "Не установлено")):
            result = {"http_status": 200, "response": {"inspectionResult": {
                "indexStatusResult": {"verdict": verdict}}}}
            self.assertEqual(index_status(result), expected)
        self.assertEqual(index_status({"http_status": 403}), "Не установлено")

    def test_snapshot_property_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "other.json"
            p.write_text(json.dumps({"site": "sc-domain:other.ru"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                gsc_snapshot(p, "example.ru")

    def test_inspection_refusal_stops_and_checkpoint_reuses_attempt(self):
        response = Mock(status_code=403)
        session = Mock()
        session.post.return_value = response
        with tempfile.TemporaryDirectory() as td, \
             patch.object(wm.Credentials, "from_authorized_user_file", return_value=Mock()), \
             patch.object(wm, "AuthorizedSession", return_value=session), \
             contextlib.redirect_stdout(io.StringIO()):
            p = Path(td) / "inspection.json"
            results, meta = wm.inspect_urls([URL, URL + "?p=2"], "sc-domain:example.ru",
                                           td, p, "2026-11-24")
            self.assertEqual(meta["requests_this_run"], 1)
            self.assertEqual(list(results), [URL])
            self.assertNotIn("response", results[URL])
            wm.inspect_urls([URL], "sc-domain:example.ru", td, p, "2026-11-24")
            self.assertEqual(session.post.call_count, 1)

    def test_existing_output_refuses_before_network(self):
        with tempfile.TemporaryDirectory() as td, patch("run.fetch_public") as network, \
             contextlib.redirect_stderr(io.StringIO()):
            out = Path(td) / "existing.xlsx"
            out.write_bytes(b"preserve")
            argv = ["run.py", "--input", "missing.json", "--domain", "example.ru",
                    "--as-of", "2026-11-24", "--output", str(out)]
            with patch("sys.argv", argv), self.assertRaises(SystemExit):
                run.main()
            network.assert_not_called()
            self.assertEqual(out.read_bytes(), b"preserve")

    def test_paid_legacy_mode_is_disabled_before_network(self):
        import checker
        with patch("checker.requests.get") as network:
            with self.assertRaises(RuntimeError):
                checker._query("google", URL)
            network.assert_not_called()


if __name__ == "__main__":
    unittest.main()
