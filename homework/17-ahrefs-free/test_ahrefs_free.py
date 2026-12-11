import contextlib
from datetime import datetime,timedelta,timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,MagicMock,patch
import urllib.error

import cache
import client
import run
import probe


class AhrefsTests(unittest.TestCase):
    def test_domain_normalization_preserves_subdomain_and_idn(self):
        self.assertEqual(client.normalize_target('https://WWW.Example.ru:443/a?q=1#b'),'example.ru')
        self.assertEqual(client.normalize_target('sub.example.ru/'),'sub.example.ru')
        self.assertEqual(client.normalize_target('https://ворота.рф/'),'xn--80ad0bajn.xn--p1ai')

    def test_invalid_targets_are_not_sent(self):
        for value in ['https://','/','file:///tmp/a','user:pass@example.ru','127.0.0.1','bad host.ru']:
            self.assertEqual(client.normalize_target(value),'',value)

    def test_no_execute_means_no_config_or_network(self):
        with patch.object(client,'get_token') as token,patch.object(client.urllib.request,'build_opener') as opener:
            c=client.AhrefsClient()
            with self.assertRaises(client.AhrefsError):c.domain_ratings(['example.ru'])
        token.assert_not_called();opener.assert_not_called()

    def test_batch_slash_matches_and_zero_is_preserved(self):
        c=client.AhrefsClient(token='test',network_allowed=True)
        with patch.object(c,'_post',return_value={'domain_rating':{'targets':[
            {'target':'example.ru/','domain_rating':0.0}]}}) as post:
            values=c.domain_ratings(['https://example.ru/a'])
        self.assertEqual(values,{'example.ru':0.0})
        self.assertEqual(post.call_args.args[1]['targets'],['example.ru'])

    def test_missing_batch_field_and_invalid_metric_are_errors(self):
        c=client.AhrefsClient(token='test',network_allowed=True)
        with patch.object(c,'_post',return_value={}),self.assertRaises(client.AhrefsError):c.domain_ratings(['example.ru'])
        for value in [-1,101,float('nan')]:
            with self.assertRaises(client.AhrefsError):client.validate_dr(value)

    def test_transport_pins_version_and_records_units_without_secret(self):
        c=client.AhrefsClient(token='fake-private',network_allowed=True)
        opener=MagicMock();response=opener.open.return_value.__enter__.return_value
        response.read.return_value=b'{"domain_rating":{"targets":[]}}';response.status=200
        response.headers={'x-api-units-cost-total':'0'}
        with patch.object(client.urllib.request,'build_opener',return_value=opener):c.domain_ratings(['example.ru'])
        req=opener.open.call_args.args[0]
        self.assertEqual(json.loads(req.data)['version'],'dr3')
        self.assertEqual(c.requests[0]['api_units_cost'],'0')
        self.assertNotIn('fake-private',json.dumps(c.requests))

    def test_http429_stops_without_long_retries(self):
        c=client.AhrefsClient(token='test',network_allowed=True)
        opener=Mock();opener.open.side_effect=urllib.error.HTTPError('https://example.com',429,'private',{},None)
        with patch.object(client.urllib.request,'build_opener',return_value=opener),self.assertRaises(client.AhrefsError):
            c.domain_rating('example.ru')
        self.assertEqual(opener.open.call_count,1)

    def test_old_cache_without_version_is_not_blended(self):
        with tempfile.TemporaryDirectory() as d:
            conn=cache.connect(Path(d)/'dr.db')
            conn.execute('INSERT INTO dr(domain,dr,checked_at) VALUES(?,?,?)',('example.ru',90,cache.now_iso()));conn.commit()
            self.assertIsNone(cache.get_fresh(conn,'example.ru'))
            cache.put(conn,'example.ru',0)
            self.assertEqual(cache.get_fresh(conn,'example.ru'),0);conn.close()

    def test_expired_or_future_cache_is_not_fresh(self):
        with tempfile.TemporaryDirectory() as d:
            conn=cache.connect(Path(d)/'dr.db');cache.put(conn,'example.ru',12)
            for offset in [-31,1]:
                stamp=(datetime.now(timezone.utc)+timedelta(days=offset)).isoformat()
                conn.execute('UPDATE dr SET checked_at=?',(stamp,));conn.commit()
                self.assertIsNone(cache.get_fresh(conn,'example.ru'))
            conn.close()

    def test_missing_api_result_is_not_cached_as_zero(self):
        with tempfile.TemporaryDirectory() as d:
            conn=cache.connect(Path(d)/'dr.db');c=Mock();c.domain_ratings.return_value={}
            rows=run.resolve(conn,c,['example.ru'],refresh=False,log=lambda m:None)
            self.assertIsNone(rows[0]['dr']);self.assertEqual(cache.stats(conn)['cached'],0);conn.close()

    def test_top_snapshot_not_used_implicitly_for_pinned_version(self):
        with tempfile.TemporaryDirectory() as d:
            conn=cache.connect(Path(d)/'dr.db');cache.put_top(conn,[{'domain':'example.ru','domain_rating':90,'rank':1}])
            c=Mock();c.domain_ratings.return_value={'example.ru':10}
            rows=run.resolve(conn,c,['example.ru'],refresh=False,log=lambda m:None)
            self.assertEqual(rows[0]['source'],'API');self.assertEqual(rows[0]['dr'],10);conn.close()

    def test_default_cli_and_probe_only_print_plans(self):
        with patch.object(cache,'connect') as connect,patch.object(client,'get_token') as token:
            with contextlib.redirect_stdout(io.StringIO()) as out:code=run.main(['--domains','example.ru'])
            self.assertEqual(code,0);self.assertEqual(json.loads(out.getvalue())['network_requests'],0)
            with contextlib.redirect_stdout(io.StringIO()) as out:probe.main([])
            self.assertEqual(json.loads(out.getvalue())['planned_requests'],5)
        connect.assert_not_called();token.assert_not_called()

    def test_existing_workbook_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'keep.xlsx';p.write_bytes(b'keep')
            with self.assertRaises(client.AhrefsError):run.write_xlsx([],None,output=p)
            self.assertEqual(p.read_bytes(),b'keep')

    def test_failure_checkpoint_survives_transport_error_without_token(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'requests.json'
            c=client.AhrefsClient(token='fake-secret',network_allowed=True,checkpoint_path=path)
            opener=Mock();opener.open.side_effect=urllib.error.URLError('connection failed')
            with patch.object(client.urllib.request,'build_opener',return_value=opener),self.assertRaises(client.AhrefsError):
                c.domain_rating('example.ru')
            raw=path.read_text(encoding='utf-8');self.assertNotIn('fake-secret',raw)
            self.assertEqual(json.loads(raw)['requests'][0]['error_type'],'URLError')


if __name__=='__main__':unittest.main()
