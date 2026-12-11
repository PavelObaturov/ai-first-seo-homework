import contextlib
from datetime import date
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,MagicMock,patch
import urllib.error

import api
import run


class WordstatTests(unittest.TestCase):
    def setUp(self):api.configure_network(False,0)

    def test_no_explicit_network_stops_before_config_or_request(self):
        with patch.object(api.paths,'key_folder') as config,patch.object(api.urllib.request,'build_opener') as opener:
            with self.assertRaises(RuntimeError):api.call('topRequests',{'phrase':'test'})
        config.assert_not_called();opener.assert_not_called()

    def test_exact_operators_and_fixed_order(self):
        self.assertEqual(api.q_exact('откатные ворота'),'"!откатные !ворота"')
        self.assertEqual(api.q_exact('откатные ворота',True),'"[!откатные !ворота]"')
        with self.assertRaises(RuntimeError):api.q_exact('"!откатные !ворота"')

    def test_top_request_uses_regions_and_rejects_invalid_count(self):
        body=api.top_request_body('ворота','213',2000)
        self.assertEqual(body['regions'],['213']);self.assertNotIn('regionIds',body)
        with self.assertRaises(RuntimeError):api.top_request_body('ворота','213',0)
        with self.assertRaises(RuntimeError):api.top_request_body('ворота','213',2001)

    def test_frequency_plan_has_four_requests_and_no_data(self):
        output=io.StringIO()
        with contextlib.redirect_stdout(output):code=run.main(['freq','откатные ворота','--region','213'])
        plan=json.loads(output.getvalue());self.assertEqual(code,0)
        self.assertEqual(plan['planned_requests'],4);self.assertEqual(plan['network_requests'],0)
        self.assertTrue(all('count' not in r for r in plan['request_bodies']))

    def test_region_scope_must_be_explicit(self):
        with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            run.main(['top','ворота'])

    def test_monthly_range_is_exact_completed_months(self):
        body=api.dynamics_body('ворота','213',months=12,as_of='2026-11-24')
        self.assertEqual(body['fromDate'],'2025-11-01T00:00:00Z')
        self.assertEqual(body['toDate'],'2026-10-31T00:00:00Z')
        leap=api.dynamics_body('ворота','213',months=1,as_of='2024-03-10')
        self.assertEqual(leap['toDate'],'2024-02-29T00:00:00Z')

    def test_masks_ignore_indented_comments_and_duplicates(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'masks.txt';p.write_text('  # comment\nворота\nворота\nзаборы\n',encoding='utf-8')
            self.assertEqual(run.read_masks(p),['ворота','заборы'])

    def test_missing_total_is_not_zero_frequency(self):
        with patch.object(api,'call',return_value={}):
            with self.assertRaises(RuntimeError):api.top_requests('ворота','213')

    def test_budget_and_folder_in_body_without_mutating_caller(self):
        api.configure_network(True,1);opener=MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value=b'{"totalCount":"3","results":[]}'
        body={'phrase':'test','regions':['213']}
        with patch.object(api.paths,'key_folder',return_value=('test-secret','test-folder')), \
             patch.object(api.urllib.request,'build_opener',return_value=opener):
            api.call('topRequests',body)
            with self.assertRaises(RuntimeError):api.call('topRequests',body)
        self.assertNotIn('folderId',body)
        sent=opener.open.call_args.args[0]
        self.assertEqual(json.loads(sent.data)['folderId'],'test-folder')
        self.assertEqual(opener.open.call_count,1)
        self.assertNotIn('test-secret',json.dumps(api.request_log()))

    def test_http429_not_repeated_and_raw_error_not_printed(self):
        api.configure_network(True,3);opener=Mock()
        opener.open.side_effect=urllib.error.HTTPError('https://example.com',429,'raw-sensitive',{},None)
        with patch.object(api.paths,'key_folder',return_value=('test','folder')), \
             patch.object(api.urllib.request,'build_opener',return_value=opener):
            with self.assertRaises(api.QuotaExceeded) as error:api.call('topRequests',{})
        self.assertEqual(opener.open.call_count,1);self.assertNotIn('raw-sensitive',str(error.exception))

    def test_existing_output_stops_before_paid_request(self):
        with tempfile.TemporaryDirectory() as d,patch.object(api.paths,'key_folder') as config:
            p=Path(d)/'audit.json';p.write_text('keep',encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                code=run.main(['freq','ворота','--region','213','--execute','--audit',str(p)])
            self.assertEqual(code,1);config.assert_not_called()
            self.assertEqual(p.read_text(encoding='utf-8'),'keep')

    def test_partial_expand_is_not_marked_complete(self):
        with tempfile.TemporaryDirectory() as d:
            seeds=Path(d)/'seeds.txt';seeds.write_text('ворота',encoding='utf-8')
            audit=Path(d)/'audit.json'
            with patch.object(api.paths,'key_folder',return_value=('test','folder')), \
                 patch.object(api,'top_requests',side_effect=RuntimeError('schema failed')), \
                 contextlib.redirect_stdout(io.StringIO()):
                code=run.main(['expand',str(seeds),'--region','213','--execute','--audit',str(audit)])
            self.assertEqual(code,1);self.assertFalse(json.loads(audit.read_text(encoding='utf-8'))['complete'])


if __name__=='__main__':unittest.main()
