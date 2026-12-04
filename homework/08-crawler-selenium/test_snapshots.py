import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from snapshots import analyze_manifest, write_new_json
from run import main


class SavedSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.html = '<html><head><title>Ворота</title><link rel="canonical" href="/catalog/?a=2"></head><body><h1>Ворота</h1><script type="application/ld+json">{"@graph":[{"@type":"Product"}]}</script></body></html>'
        (self.root / 'page.html').write_text(self.html, encoding='utf-8')
        self.entry = dict(url='https://example.com/catalog/?a=2', html_file='page.html',
                          html_sha256=hashlib.sha256(self.html.encode()).hexdigest(),
                          captured_at='2026-11-23T10:00:00+00:00',
                          source_kind='rendered_dom', renderer='test fixture; no browser')

    def tearDown(self):
        self.temp.cleanup()

    def analyze(self, entries=None, **kwargs):
        path = self.root / 'input.json'
        path.write_text(json.dumps({'schema_version':1, 'snapshots':entries or [self.entry]}), encoding='utf-8')
        return analyze_manifest(path, **kwargs)

    def test_unknown_http_is_not_200_or_indexable(self):
        row = self.analyze()['rows'][0]
        self.assertIsNone(row['status_code'])
        self.assertEqual(row['indexable'], 'Неизвестно')

    def test_source_kind_is_not_promoted_to_rendered(self):
        self.entry.update(source_kind='http_snapshot', renderer=None)
        self.assertEqual(self.analyze()['rows'][0]['source_kind'], 'http_snapshot')

    def test_canonical_schema_and_utf8_bytes(self):
        row = self.analyze()['rows'][0]
        self.assertEqual(row['canonical'], self.entry['url'])
        self.assertEqual(row['schema_types'], 'Product')
        self.assertEqual(row['size_bytes'], len(self.html.encode('utf-8')))

    def test_query_difference_is_not_self_canonical(self):
        self.entry.update(url='https://example.com/catalog/?a=1', status_code=200,
                          http_evidence='fixture', headers_observed=True, robots_blocked=False)
        self.assertEqual(self.analyze()['rows'][0]['indexability_status'], 'Canonicalised')

    def test_metadata_required_for_http(self):
        self.entry['status_code'] = 200
        with self.assertRaisesRegex(ValueError, 'evidence'):
            self.analyze()

    def test_missing_header_observation_keeps_unknown(self):
        self.entry.update(status_code=200, http_evidence='fixture', robots_blocked=False)
        self.assertEqual(self.analyze()['rows'][0]['indexable'], 'Неизвестно')

    def test_recorded_header_noindex_is_used(self):
        self.entry.update(status_code=200, http_evidence='fixture', headers_observed=True,
                          robots_blocked=False, x_robots_tag='noindex')
        self.assertEqual(self.analyze()['rows'][0]['indexability_status'], 'noindex')

    def test_tampered_snapshot_rejected(self):
        (self.root / 'page.html').write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            self.analyze()

    def test_duplicates_and_limit_fail_instead_of_truncation(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.analyze([self.entry, dict(self.entry)])
        with self.assertRaisesRegex(ValueError, 'limit'):
            self.analyze([self.entry, dict(self.entry)], max_pages=1)

    def test_renderer_and_time_provenance_required(self):
        self.entry.pop('renderer')
        with self.assertRaisesRegex(ValueError, 'renderer'):
            self.analyze()
        self.entry.update(renderer='fixture', captured_at='2026-11-23T00:00:00')
        with self.assertRaisesRegex(ValueError, 'timezone'):
            self.analyze()

    def test_previous_output_preserved(self):
        target = self.root / 'out.json'
        write_new_json(target, {'first':True})
        with self.assertRaises(FileExistsError):
            write_new_json(target, {'first':False})
        self.assertEqual(json.loads(target.read_text())['first'], True)

    def test_plan_never_initializes_network_or_browser(self):
        with patch('socket.socket', side_effect=AssertionError('network attempted')):
            self.assertEqual(main(['--url', 'https://example.com']), 0)


if __name__ == '__main__':
    unittest.main()
