import unittest
from unittest.mock import MagicMock
from webmaster_export import base_body,BaseExportClient


class BaseExportTests(unittest.TestCase):
    def test_never_pro_and_exact_path(self):
        body=base_body('https://example.com/a/',['2026-11-20','2026-11-19'])
        self.assertEqual(body['use_pro_tariff'],'false')
        self.assertEqual(body['paths'],['/a/'])
        self.assertEqual(body['region_ids'],[])

    def test_dates_and_query_guard(self):
        with self.assertRaises(ValueError):base_body('https://example.com/?x=1',['2026-11-20'])
        with self.assertRaises(ValueError):base_body('https://example.com/',['2026-11-20']*2)

    def test_host_and_pro_report_guard(self):
        client=object.__new__(BaseExportClient)
        client.host_id='https:example.com:443';client.call=MagicMock(return_value={'pro_quota_used':1})
        with self.assertRaises(ValueError):client.start('https://other.com/',['2026-11-20'])
        client.call.assert_not_called()
        with self.assertRaises(RuntimeError):client.start('https://example.com/',['2026-11-20'])
        self.assertEqual(client.call.call_args.args[2]['use_pro_tariff'],'false')


if __name__=='__main__':unittest.main()
