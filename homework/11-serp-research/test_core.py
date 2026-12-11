import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import build_core, collect_sources, manual_queries, saved_gsc_page_queries, validate_url
from run import main


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.url='https://example.com/catalog/'
        self.path=self.root/'gsc.json'
        self.doc=dict(site='sc-domain:example.com', start_date='2026-10-24',end_date='2026-11-20',
                      date_timezone='PT',reports={'joint':[
                          dict(query='Откатные ворота',page=self.url,impressions=10,clicks=1,ctr=.1,position=5),
                          dict(query='Другая страница',page=self.url+'child/',impressions=100,clicks=5,ctr=.05,position=3)]})
        self.save()

    def tearDown(self):
        self.temp.cleanup()

    def save(self):
        self.path.write_text(json.dumps(self.doc,ensure_ascii=False),encoding='utf-8')

    def test_exact_page_not_path_substring(self):
        result=saved_gsc_page_queries(self.path,self.url)
        self.assertEqual(len(result['rows']),1)
        self.assertEqual(result['rows'][0]['impressions'],10)
        self.assertTrue(result['provenance']['limited_site_report_not_full_page_core'])

    def test_separate_aggregates_never_joined(self):
        self.doc['reports']={'queries':[{'query':'X'}],'pages':[{'page':self.url}]}
        self.save()
        with self.assertRaisesRegex(ValueError,'joint'):
            saved_gsc_page_queries(self.path,self.url)

    def test_scheme_host_and_slash_are_not_guessed(self):
        for other in ('http://example.com/catalog/','https://www.example.com/catalog/','https://example.com/catalog'):
            self.assertEqual(saved_gsc_page_queries(self.path,other)['state'],'empty')

    def test_manual_normalizes_deduplicates_no_invented_metrics(self):
        manual=self.root/'kw.txt'
        manual.write_text(' Откатные  ворота\nоткатные ВОРОТА\nНовый запрос\n',encoding='utf-8')
        core=build_core(self.url,{'gsc':saved_gsc_page_queries(self.path,self.url),'manual':manual_queries(manual)})
        self.assertEqual(core['selected'],2)
        first=core['queries'][0]
        self.assertEqual(first['sources'],['gsc','manual'])
        self.assertEqual(first['measurements']['manual'],[])
        self.assertEqual(core['queries'][1]['measurements']['manual'],[])

    def test_source_metrics_remain_separate(self):
        a=saved_gsc_page_queries(self.path,self.url)
        b=dict(source='webmaster',state='ok',rows=[dict(query='Откатные ворота',impressions=1000,clicks=50)])
        row=build_core(self.url,{'gsc':a,'webmaster':b})['queries'][0]
        self.assertNotIn('impressions',row)
        self.assertEqual(row['measurements']['gsc'][0]['impressions'],10)
        self.assertEqual(row['measurements']['webmaster'][0]['impressions'],1000)

    def test_failed_source_does_not_stop_good_source_or_leak_error(self):
        def bad():
            raise RuntimeError('secret-token-from-provider')
        result=collect_sources({'gsc':lambda:saved_gsc_page_queries(self.path,self.url),'webmaster':bad})
        core=build_core(self.url,result)
        self.assertEqual(core['selected'],1)
        self.assertEqual(core['source_status']['webmaster']['state'],'error')
        self.assertNotIn('secret-token',json.dumps(core))

    def test_all_failed_or_empty_stops(self):
        with self.assertRaisesRegex(ValueError,'No page-specific'):
            build_core(self.url,{'gsc':dict(state='empty',rows=[])})

    def test_known_safe_auth_errors_are_actionable(self):
        from gsc_client import GSCError
        from webmaster_page import WebmasterPageError
        def bad_gsc():raise GSCError('RefreshError')
        def bad_wm():raise WebmasterPageError('[ERROR] Токен Вебмастера истёк — обновите YANDEX_TOKEN')
        result=collect_sources({'gsc':bad_gsc,'webmaster':bad_wm})
        self.assertIn('authorize.py',result['gsc']['message'])
        self.assertIn('YANDEX_TOKEN',result['webmaster']['message'])

    def test_top_is_explicit_no_cross_source_sum(self):
        a=saved_gsc_page_queries(self.path,self.url)
        b=dict(source='webmaster',state='ok',rows=[dict(query='Другое',impressions=10000,clicks=100)])
        core=build_core(self.url,{'gsc':a,'webmaster':b},top=1)
        self.assertEqual(core['queries'][0]['query'],'откатные ворота')
        self.assertEqual(len(core['unselected_queries']),1)

    def test_invalid_metric_is_not_zero(self):
        self.doc['reports']['joint'][0]['clicks']=None
        self.save()
        with self.assertRaisesRegex(ValueError,'metric'):
            saved_gsc_page_queries(self.path,self.url)

    def test_local_cli_and_previous_result(self):
        target=self.root/'output.json'
        args=['--url',self.url,'--saved-gsc',str(self.path),'--output',str(target)]
        with patch('socket.socket',side_effect=AssertionError('Network attempted')):
            self.assertEqual(main(args),0)
            self.assertEqual(main(args),1)
        self.assertEqual(json.loads(target.read_text(encoding='utf-8'))['core']['selected'],1)

    def test_html_wrong_url_and_hash_rejected(self):
        html=self.root/'page.html'
        html.write_text('<h1>Ворота</h1>',encoding='utf-8')
        manifest=self.root/'manifest.json'
        entry=dict(url=self.url,html_file=str(html),html_sha256='wrong',source_kind='http_snapshot',captured_at='2026-11-23T12:00:00+03:00')
        manifest.write_text(json.dumps({'schema_version':1,'snapshots':[entry]}),encoding='utf-8')
        target=self.root/'wrong.json'
        args=['--url',self.url,'--saved-gsc',str(self.path),'--output',str(target),'--html-file',str(html),'--page-manifest',str(manifest)]
        self.assertEqual(main(args),1)
        self.assertFalse(target.exists())
        entry['html_sha256']=hashlib.sha256(html.read_bytes()).hexdigest()
        entry['url']='https://example.com/other/'
        manifest.write_text(json.dumps({'schema_version':1,'snapshots':[entry]}),encoding='utf-8')
        self.assertEqual(main(args),1)
        self.assertFalse(target.exists())

    def test_url_credentials_or_fragment_rejected(self):
        for url in ('https://name:password@example.com/','https://example.com/#x'):
            with self.assertRaises(ValueError):
                validate_url(url)


if __name__=='__main__':
    unittest.main()
