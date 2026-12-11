from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import api
import browser
import paths
import run


class FakeResponse:
    def __init__(self, status=200, payload=None, text="", content_type="application/json"):
        self.status_code = status
        self._payload = payload
        self.text = text
        self.headers = {"content-type": content_type}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class WordKeeperAcceptance(unittest.TestCase):
    def test_wordstat_operators(self):
        self.assertEqual(api.q_base('откатные ворота'), 'откатные ворота')
        self.assertEqual(api.q_phrase('откатные ворота'), '"откатные ворота"')
        self.assertEqual(api.q_exact('откатные ворота'), '"!откатные !ворота"')
        self.assertEqual(api.q_exact('откатные ворота', True), '"[!откатные !ворота]"')

    def test_sanitize_removes_existing_operators(self):
        self.assertEqual(api.sanitize('[!ворота] -бесплатно +цена'), 'ворота бесплатно цена')

    def test_read_lines_utf8_and_cp1251(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name, enc in [('u.txt', 'utf-8'), ('c.txt', 'cp1251')]:
                p = root / name
                p.write_bytes('маска\n\nворота\n'.encode(enc))
                self.assertEqual(run.read_lines(str(p)), ['маска', 'ворота'])

    def test_save_xlsx_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / 'out.xlsx'
            run.save_xlsx([{'phrase': 'ворота', 'exact': 1}], out)
            with self.assertRaises(FileExistsError):
                run.save_xlsx([], out)

    def test_balance_validates_http_and_schema(self):
        with patch.object(paths, 'token', return_value='secret'):
            with patch('api.requests.get', return_value=FakeResponse(500, {})):
                with self.assertRaisesRegex(api.WordKeeperError, 'HTTP 500'):
                    api.balance()
            with patch('api.requests.get', return_value=FakeResponse(200, [])):
                with self.assertRaisesRegex(api.WordKeeperError, 'схема'):
                    api.balance()

    def test_balance_success(self):
        with patch.object(paths, 'token', return_value='secret'):
            with patch('api.requests.get', return_value=FakeResponse(200, {'balance': {'limit': 7, 'rub': 3}})):
                self.assertEqual(api.balance(), {'limit': 7, 'rub': 3})

    def test_non_json_error_hides_body_and_token(self):
        response = FakeResponse(502, ValueError(), text='secret reflected', content_type='text/html')
        with patch.object(paths, 'token', return_value='secret'):
            with patch('api.requests.post', return_value=response), patch('api.time.sleep'):
                with self.assertRaises(api.WordKeeperError) as caught:
                    api._post('all_cores', {}, retries=1)
        message = str(caught.exception)
        self.assertNotIn('secret', message)
        self.assertNotIn('reflected', message)
        self.assertIn('text/html', message)

    def test_browser_limits_before_playwright(self):
        with self.assertRaisesRegex(browser.BrowserError, '500'):
            browser.parse_phrases([f'q{i}' for i in range(501)], 213)
        with self.assertRaisesRegex(browser.BrowserError, '500'):
            browser.parse_phrases(['ворота'], 213, [f'm{i}' for i in range(501)])

    def test_browser_region_validation_before_playwright(self):
        with self.assertRaisesRegex(browser.BrowserError, 'region_id'):
            browser.parse_phrases(['ворота'], 'Москва')

    def test_read_export(self):
        content = 'Группа;Фраза;Кол-во слов;Тип;W\nA;ворота;1;wordstat;123\n'
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'export.csv'
            path.write_bytes(content.encode('cp1251'))
            self.assertEqual(browser.read_export(path), [{'phrase': 'ворота', 'words': '1', 'kind': 'wordstat', 'freq': 123}])

    def test_plan_contains_no_network_or_secret(self):
        args = SimpleNamespace(cmd='freq', file=None, phrase='ворота', geo='213', kind='exact', fixed_order=False)
        plan = run.local_plan(args)
        self.assertEqual(plan['network_requests'], 0)
        self.assertEqual(plan['phrases'], 1)
        self.assertNotIn('token', json.dumps(plan).lower())

    def test_missing_access_is_explicit(self):
        with patch.dict(os.environ, {'WORDKEEPER_TOKEN': ''}, clear=False):
            with self.assertRaisesRegex(RuntimeError, 'WORDKEEPER_TOKEN'):
                paths.token()


if __name__ == '__main__':
    unittest.main(verbosity=2)
