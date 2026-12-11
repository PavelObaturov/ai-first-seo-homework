"""Offline acceptance checks. All SERPs below are fabricated test fixtures."""
import contextlib
import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL))
import cache
import fetcher
import region_resolver
import validate_input
import run as cli

TEST_PARENT = SKILL.parents[1] / 'tmp' / 'positions_2026-11-23'
TEST_PARENT.mkdir(parents=True, exist_ok=True)


class PositionsAcceptance(unittest.TestCase):
    def setUp(self):
        self.network = patch.object(socket.socket, 'connect', side_effect=AssertionError('Network forbidden in offline tests'))
        self.network.start()
        self.addCleanup(self.network.stop)
        self.path = Path(tempfile.mkdtemp(prefix='test_', dir=TEST_PARENT))
        self.assertTrue(self.path.resolve().is_relative_to(TEST_PARENT.resolve()))

    def test_missing_and_placeholder_access_rejected(self):
        for user, key in [('', ''), ('your_user_id','your_api_key')]:
            with patch.dict(os.environ, {'XMLRIVER_USER_ID':user,'XMLRIVER_API_KEY':key}):
                with self.assertRaises(ValueError):
                    fetcher.check_keys()

    def test_input_cleaning_preserves_order_and_removes_repeated_requests(self):
        source = self.path / 'input.csv'
        source.write_text('keyword\n откатные ворота \n\"   \"\nоткатные ворота\nэлектропривод\n',encoding='utf-8')
        self.assertEqual(cli._load_keywords(source), ['откатные ворота','электропривод'])
        self.assertTrue(validate_input.validate_excel(source)[0])
        source.write_text('keyword\n\"   \"\n',encoding='utf-8')
        self.assertFalse(validate_input.validate_excel(source)[0])

    def test_missing_column_is_not_reported_as_success(self):
        source = self.path / 'invalid.csv'
        source.write_text('url\nhttps://example.org\n',encoding='utf-8')
        ok, message = validate_input.validate_excel(source)
        self.assertFalse(ok)
        self.assertIn('keyword',message)

    def test_one_serp_for_duplicates_and_other_domain_uses_same_cache(self):
        store = {}
        urls = ['https://example.org/a','https://other.test/b']
        with patch.object(fetcher,'_fetch_serp_yandex',return_value=urls) as request, patch.object(fetcher.time,'sleep'):
            serps = fetcher.fetch_serps(['фраза','фраза'],cache=store,max_workers=2)
            self.assertEqual(request.call_count,1)
            self.assertEqual([x[0] for x in serps],['фраза','фраза'])
            self.assertEqual(fetcher.positions_from_serps(serps,'example.org')[0]['position'],1)
            reused = fetcher.fetch_serps(['фраза'],cache=store,max_workers=1)
            self.assertEqual(fetcher.positions_from_serps(reused,'other.test')[0]['position'],2)
            self.assertEqual(request.call_count,1)

    def test_error_is_distinct_from_valid_empty_serp_and_not_cached(self):
        store = {}
        with patch.object(fetcher,'_fetch_serp_yandex',side_effect=lambda word, region: None if word=='ошибка' else []), patch.object(fetcher.time,'sleep'):
            serps = fetcher.fetch_serps(['ошибка','пусто'],cache=store,max_workers=1)
        self.assertEqual([r['position'] for r in fetcher.positions_from_serps(serps,'example.org')],[-1,0])
        self.assertEqual([r['request_status'] for r in fetcher.competitors_from_serps(serps)],['error','ok'])
        self.assertEqual(len(store),1)
        self.assertIn('пусто',next(iter(store)))

    def test_google_cache_does_not_cross_languages_or_depths(self):
        store = {}
        with patch.object(fetcher,'_fetch_serp_google',return_value=['https://example.org']) as request, patch.object(fetcher.time,'sleep'):
            with patch.object(fetcher,'GOOGLE_LR_DEFAULT','ru'):
                fetcher.fetch_serps(['фраза'],engine='google',cache=store,max_workers=1)
            with patch.object(fetcher,'GOOGLE_LR_DEFAULT','en'):
                fetcher.fetch_serps(['фраза'],engine='google',cache=store,max_workers=1)
            with patch.object(fetcher,'GOOGLE_LR_DEFAULT','en'), patch.object(fetcher,'GOOGLE_PAGES',2):
                fetcher.fetch_serps(['фраза'],engine='google',cache=store,max_workers=1)
            self.assertEqual(request.call_count,3)

    def test_google_uses_one_based_pages(self):
        with patch.object(fetcher,'_google_page',side_effect=[(['https://a.test'],True),(['https://b.test'],True),(['https://c.test'],True)]) as page, patch.object(fetcher.time,'sleep'):
            self.assertEqual(len(fetcher._fetch_serp_google('фраза','123','456')),3)
        self.assertEqual([call.args[3] for call in page.call_args_list],[1,2,3])

    def test_atomic_cache_and_expired_future_timestamp(self):
        target = self.path / 'cache.json'
        with patch.object(cache,'CACHE_FILE',target):
            store = {}
            cache.put_serp(store,'fixture',['https://example.org'])
            cache.save_cache(store)
            self.assertEqual(cache.load_cache(),store)
            self.assertEqual(cache.get_serp(store,'fixture'),['https://example.org'])
        self.assertEqual(list(self.path.glob('*.tmp')),[])
        for hours in [-25,1]:
            stamp=(datetime.now()+timedelta(hours=hours)).strftime(cache._TS_FMT)
            self.assertFalse(cache.is_cache_valid({'ts':stamp}))

    def test_hostname_boundary_and_port(self):
        for url in ['https://www.example.org:443/a','https://sub.example.org/a']:
            self.assertTrue(fetcher._domain_matches(url,'example.org'))
        for url in ['https://notexample.org/','https://example.org.evil.test/']:
            self.assertFalse(fetcher._domain_matches(url,'example.org'))

    def test_secrets_are_not_in_network_or_api_error_log(self):
        user,key='offline_user_fixture','offline_key_fixture'
        exception=fetcher.requests.ConnectionError(f'https://xmlriver.com/?user={user}&key={key}')
        output=io.StringIO()
        with patch.dict(os.environ,{'XMLRIVER_USER_ID':user,'XMLRIVER_API_KEY':key}), patch.object(fetcher.requests,'get',side_effect=exception), patch.object(fetcher.time,'sleep'), contextlib.redirect_stdout(output):
            self.assertIsNone(fetcher._fetch_serp_yandex('fixture',213))
            self.assertEqual(fetcher._google_page('fixture',None,None,1),([],False))
            print(fetcher._safe_api_message(f'{user}:{key}'))
        self.assertNotIn(user,output.getvalue())
        self.assertNotIn(key,output.getvalue())

    def test_reference_cities_and_ambiguity(self):
        self.assertEqual(region_resolver.resolve_yandex('Москва')[0][0],213)
        self.assertEqual(region_resolver.resolve_google('Москва'),[(1011969,'Moscow','RU')])
        self.assertEqual(region_resolver.xmlriver_country_id('RU'),'2643')
        refs=self.path/'refs'
        refs.mkdir()
        (refs/'google_geo.csv').write_text('Criteria ID,Name,Country Code,Target Type,Status\n1,Testcity,RU,City,Active\n2,Testcity,BY,City,Active\n',encoding='utf-8')
        with patch.object(region_resolver,'KNOWLEDGE_BASE',refs):
            self.assertEqual(len(region_resolver.resolve_google('Testcity')),2)

    def test_unknown_city_stops_before_fetch_and_does_not_create_report(self):
        source=self.path/'input.csv'
        source.write_text('keyword\nфраза\n',encoding='utf-8')
        target=self.path/'result.xlsx'
        argv=['run.py','--input',str(source),'--domain','example.org','--engine','google','--city','unknown-fixture','--output',str(target)]
        with patch.object(sys,'argv',argv), patch.object(cli,'check_keys'), patch.object(cli,'resolve_google',return_value=[]), patch.object(cli,'fetch_serps',side_effect=AssertionError('Fetch must not run')), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(),1)
        self.assertFalse(target.exists())

    def test_existing_output_is_preserved_before_api_or_key_checks(self):
        target=self.path/'existing.xlsx'
        target.write_bytes(b'existing report fixture')
        argv=['run.py','--input','not-required.csv','--domain','example.org','--output',str(target)]
        with patch.object(sys,'argv',argv), patch.object(cli,'check_keys',side_effect=AssertionError('No access check expected')), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                cli.main()
        self.assertEqual(result.exception.code,2)
        self.assertEqual(target.read_bytes(),b'existing report fixture')


if __name__=='__main__':
    unittest.main(verbosity=2)
