import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from bundle_io import read_bundle
from serp_parse import parse_serp


class LiveSerpBundleTests(unittest.TestCase):
    def test_provider_code_15_is_confirmed_empty_serp(self):
        self.assertEqual(parse_serp(b'<error code="15"/>', 'google'), {'organic': [], 'features': {}})

    def test_saved_empty_provider_response_is_not_a_collection_error(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            raw = root / 'empty.xml'
            raw.write_bytes(b'<error code="15"/>')
            bundle = {
                'schema_version': 1,
                'dataset_kind': 'saved_provider_response',
                'records': [{
                    'engine': 'google',
                    'keyword': 'откатные ворота',
                    'captured_at': '2026-12-11T10:00:00+03:00',
                    'complete': True,
                    'requested_depth': 10,
                    'geo': {'loc': '1011969', 'country': '2643', 'language': 'ru'},
                    'raw_xml': [{'page': 1, 'file': 'empty.xml', 'sha256': hashlib.sha256(raw.read_bytes()).hexdigest()}],
                }],
            }
            path = root / 'bundle.json'
            path.write_text(json.dumps(bundle, ensure_ascii=False), encoding='utf-8')
            kind, records = read_bundle(path)
            self.assertEqual(kind, 'saved_provider_response')
            self.assertEqual(records[0]['state'], 'empty')
            self.assertEqual(records[0]['serp']['organic'], [])


if __name__ == '__main__':
    unittest.main()
