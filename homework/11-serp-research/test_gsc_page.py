import unittest
from unittest.mock import MagicMock,patch
from gsc_page import page_request, fetch_page_queries, collect_gsc
from gsc_client import GSCError


class GSCPageTests(unittest.TestCase):
    def test_exact_page_not_contains(self):
        body=page_request('https://example.com/a/?b=1','2026-10-24','2026-11-20',100)
        self.assertEqual(body['dimensionFilterGroups'][0]['filters'],[dict(dimension='page',operator='equals',expression='https://example.com/a/?b=1')])
        self.assertEqual(body['dimensions'],['query'])
        self.assertEqual(body['dataState'],'final')

    def test_input_validated_before_auth(self):
        with patch('gsc_page.authenticate') as auth:
            with self.assertRaises(ValueError):
                collect_gsc('unused','unused','https://example.com/','2026-11-20','2026-10-24')
            auth.assert_not_called()

    def test_one_call_and_metadata_cap(self):
        response=dict(rows=[dict(keys=['ворота'],impressions=20,clicks=2,position=3,ctr=.1)],responseAggregationType='byPage')
        with patch('gsc_page._query',return_value=response) as query:
            result=fetch_page_queries(object(),'sc-domain:example.com','https://example.com/','2026-10-24','2026-11-20',1)
            query.assert_called_once()
        self.assertTrue(result['provenance']['limit_reached'])
        self.assertEqual(result['rows'][0]['page'],'https://example.com/')

    def test_error_not_empty(self):
        with patch('gsc_page._query',side_effect=GSCError('HTTP401')):
            with self.assertRaises(GSCError):
                fetch_page_queries(object(),'site','https://example.com/','2026-10-24','2026-11-20')

    def test_duplicate_rows_stop(self):
        row=dict(keys=['ворота'],impressions=20,clicks=2,position=3,ctr=.1)
        with patch('gsc_page._query',return_value={'rows':[row,row]}):
            with self.assertRaises(GSCError):
                fetch_page_queries(object(),'site','https://example.com/','2026-10-24','2026-11-20')

    def test_empty_kept_as_empty(self):
        with patch('gsc_page._query',return_value={}):
            result=fetch_page_queries(object(),'site','https://example.com/','2026-10-24','2026-11-20')
        self.assertEqual(result['state'],'empty')
        self.assertFalse(result['provenance']['limit_reached'])


if __name__=='__main__':
    unittest.main()
