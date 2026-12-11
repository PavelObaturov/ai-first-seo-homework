import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock
from webmaster_page import request_body,parse_response,collect_webmaster,WebmasterPageError


class WebmasterPageTests(unittest.TestCase):
    def test_exact_host_relative_path_preserves_query_not_substring(self):
        body=request_body('https://example.com/a/?x=1',10)
        self.assertEqual(body['filters']['text_filters'][0],dict(text_indicator='URL',operation='TEXT_MATCH',value='/a/?x=1'))
        self.assertEqual(body['text_indicator'],'QUERY')

    def test_path_is_exact_and_does_not_match_descendants(self):
        self.assertEqual(request_body('https://example.com/otkat/')['filters']['text_filters'][0],dict(text_indicator='URL',operation='TEXT_MATCH',value='/otkat/'))
        self.assertEqual(request_body('https://example.com')['filters']['text_filters'][0]['value'],'/')

    def test_encoded_url_and_offset_are_preserved(self):
        body=request_body('https://example.com/%D0%B0/?a=1&b=2',500,500)
        self.assertEqual(body['offset'],500)
        self.assertEqual(body['filters']['text_filters'][0]['value'],'/%D0%B0/?a=1&b=2')
        for invalid in [-1,True,2147483648]:
            with self.assertRaises(ValueError):request_body('https://example.com/',500,invalid)

    def test_daily_position_weight_and_ratio(self):
        payload={'count':1,'text_indicator_to_statistics':[{'text_indicator':{'type':'QUERY','value':'ворота'},'statistics':[
            dict(date='2026-11-10',field='IMPRESSIONS',value=10),dict(date='2026-11-10',field='CLICKS',value=2),dict(date='2026-11-10',field='POSITION',value=2),
            dict(date='2026-11-11',field='IMPRESSIONS',value=30),dict(date='2026-11-11',field='CLICKS',value=2),dict(date='2026-11-11',field='POSITION',value=6)]}]}
        row=parse_response(payload,'https://example.com/',request_body('https://example.com/'))['rows'][0]
        self.assertEqual(row['position'],5)
        self.assertEqual(row['ctr'],.1)

    def test_empty_not_error_and_missing_schema_error(self):
        body=request_body('https://example.com/')
        self.assertEqual(parse_response({'count':0,'text_indicator_to_statistics':[]},'https://example.com/',body)['state'],'empty')
        with self.assertRaises(WebmasterPageError):
            parse_response({},'https://example.com/',body)

    def test_wrong_origin_before_network(self):
        transport=MagicMock()
        with self.assertRaises(ValueError):
            collect_webmaster('unused','https://example.com/','https:other.org:443',session=transport)
        transport.post.assert_not_called()

    def test_rejection_is_one_request_without_fallback_or_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'.env'
            path.write_text('YANDEX_WEBMASTER_TOKEN=test-only-secret\nYANDEX_WEBMASTER_USER_ID=1',encoding='utf-8')
            transport=MagicMock()
            transport.post.return_value.status_code=400
            with self.assertRaises(WebmasterPageError) as caught:
                collect_webmaster(path,'https://example.com/','https:example.com:443',session=transport)
            self.assertNotIn('test-only-secret',str(caught.exception))
            transport.post.assert_called_once()
            self.assertFalse(transport.post.call_args.kwargs['allow_redirects'])


if __name__=='__main__':
    unittest.main()
