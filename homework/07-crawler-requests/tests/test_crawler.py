"""Offline checks of crawl boundaries and factual HTTP metadata."""
from pathlib import Path
import contextlib
import io
import socket
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SKILL=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SKILL))
import cache
import crawler
import seo


def response(code=200,content_type='text/html',body='<html><title>Проверка</title><body>Текст</body></html>',extra=None):
    item=Mock()
    item.status_code=code
    item.headers={'Content-Type':content_type,**(extra or {})}
    item.encoding='utf-8'
    item.iter_content.return_value=[body.encode('utf-8')]
    item.__enter__=Mock(return_value=item)
    item.__exit__=Mock(return_value=False)
    return item


def failed_record(url='https://example.org/'):
    return {'url':url,'final_url':url,'status_code':404,'content_type':'text/html',
            'x_robots':'','response_time':None,'redirect_chain':[],
            'from_cache':False,'html':None,'error':'HTTP 404'}


class CrawlerAcceptance(unittest.TestCase):
    def setUp(self):
        blocker=patch.object(socket.socket,'connect',side_effect=AssertionError('Network forbidden in tests'))
        blocker.start()
        self.addCleanup(blocker.stop)
        parent=SKILL.parents[1]/'tmp'/'crawler_2026-11-23'
        parent.mkdir(parents=True,exist_ok=True)
        self.folder=Path(tempfile.mkdtemp(prefix='test_',dir=parent))
        self.assertTrue(self.folder.resolve().is_relative_to(parent.resolve()))
        location=patch.object(cache,'CACHE_DIR',self.folder/'cache')
        location.start()
        self.addCleanup(location.stop)

    def test_start_url_disallowed_before_fetch(self):
        robot=Mock(error='',allowed=Mock(return_value=False))
        with patch.object(crawler,'Robots',return_value=robot), patch.object(crawler,'_fetch',side_effect=AssertionError('Must not fetch')), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(crawler.crawl('example.org',max_pages=1),[])

    def test_robots_failure_stops_before_fetch(self):
        with patch.object(crawler,'Robots',return_value=Mock(error='HTTP 503')), patch.object(crawler,'_fetch',side_effect=AssertionError('Must not fetch')):
            with self.assertRaises(RuntimeError):
                crawler.crawl('example.org',max_pages=1)

    def test_failed_page_stays_in_report(self):
        robot=Mock(error='',allowed=Mock(return_value=True))
        with patch.object(crawler,'Robots',return_value=robot), patch.object(crawler,'_fetch',return_value=failed_record()), contextlib.redirect_stdout(io.StringIO()):
            rows=crawler.crawl('example.org',max_pages=1)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['status_code'],404)
        self.assertEqual(rows[0]['error'],'HTTP 404')
        self.assertNotEqual(rows[0]['indexable'],'Да')

    def test_non_html_body_not_read_or_cached(self):
        item=response(content_type='application/pdf')
        session=Mock(get=Mock(return_value=item))
        with patch.object(crawler,'_session',return_value=session), patch.object(crawler.time,'sleep'):
            row=crawler._fetch('https://example.org/a.pdf','example.org',0,False,[],1)
        self.assertIn('Не HTML',row['error'])
        item.iter_content.assert_not_called()
        self.assertFalse(list(self.folder.rglob('*.html')))

    def test_external_redirect_is_not_followed(self):
        item=response(302,extra={'Location':'https://outside.test/'})
        session=Mock(get=Mock(return_value=item))
        with patch.object(crawler,'_session',return_value=session), patch.object(crawler.time,'sleep'):
            row=crawler._fetch('https://example.org/','example.org',0,False,[],1)
        self.assertEqual(session.get.call_count,1)
        self.assertEqual(row['status_code'],302)
        self.assertIn('Внешний',row['error'])

    def test_cache_preserves_headers_status_and_final_url(self):
        redirect=response(301,extra={'Location':'/new/'})
        html=response(extra={'X-Robots-Tag':'noindex'})
        session=Mock(get=Mock(side_effect=[redirect,html]))
        with patch.object(crawler,'_session',return_value=session), patch.object(crawler.time,'sleep'):
            live=crawler._fetch('https://example.org/old/','example.org',0,False,[],1)
            cached=crawler._fetch('https://example.org/old/','example.org',0,False,[],1)
        self.assertFalse(live['from_cache'])
        self.assertTrue(cached['from_cache'])
        self.assertEqual(session.get.call_count,2)
        self.assertEqual(cached['x_robots'],'noindex')
        self.assertEqual(cached['final_url'],'https://example.org/new/')
        self.assertEqual(cached['redirect_chain'][0]['status'],301)
        self.assertEqual(cached['status_code'],200)

    def test_plain_html_without_metadata_is_not_treated_as_http_200(self):
        cache.save_html_cache('https://example.org/','fixture','example.org')
        self.assertIsNone(cache.load_fetch_cache('https://example.org/','example.org'))

    def test_relative_canonical_and_query_difference(self):
        row=seo.extract_page('<link rel="canonical" href="/a/?x=1"><body>Текст</body>','https://example.org/a/?x=1',status_code=200)
        self.assertEqual(row['canonical'],'https://example.org/a/?x=1')
        self.assertEqual(row['indexable'],'Да')
        other=seo.extract_page('<link rel="canonical" href="/a/?x=2"><body>Текст</body>','https://example.org/a/?x=1',status_code=200)
        self.assertEqual(other['indexability_status'],'Canonicalised')

    def test_json_ld_in_body_and_graph_survives_text_cleaning(self):
        html='<body><script type="application/ld+json">{"@graph":[{"@type":"Product"}]}</script><p>Привет</p></body>'
        row=seo.extract_page(html,'https://example.org/')
        self.assertIn('Product',row['schema_types'])
        self.assertEqual(row['word_count'],1)
        self.assertEqual(row['size_bytes'],len(html.encode('utf-8')))

    def test_cookie_gate_stops_without_retry_or_setting_cookie(self):
        item=response(body='<script>document.cookie="challenge=value";location.reload()</script>')
        session=Mock(get=Mock(return_value=item))
        with patch.object(crawler,'_session',return_value=session), patch.object(crawler.time,'sleep'):
            row=crawler._fetch('https://example.org/','example.org',0,False,[],1)
        self.assertIn('заглушка',row['error'])
        self.assertEqual(session.get.call_count,1)
        session.cookies.set.assert_not_called()


if __name__=='__main__':
    unittest.main(verbosity=2)
