import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import load_workbook
import ga4_client as c
import run
from exporter import to_excel


def response(dims, metrics, values, count=None, types=None, **metadata):
    return {'dimensionHeaders': [{'name': d} for d in dims],
        'metricHeaders': [{'name': m, 'type': t} for m, t in zip(
            metrics, types or ['TYPE_INTEGER']*len(metrics))],
        'rows': [{'dimensionValues': [{'value': str(v)} for v in row[:len(dims)]],
                  'metricValues': [{'value': str(v)} for v in row[len(dims):]]} for row in values],
        'rowCount': len(values) if count is None else count, 'metadata': metadata}


class GA4Tests(unittest.TestCase):
    def setUp(self):
        c.configure(['vorota-vam.ru', 'www.vorota-vam.ru'])

    def fetch(self, dims, metrics, **kw):
        return c.fetch_report(None, '123', '2026-10-24', '2026-11-20', dims, metrics, **kw)

    def test_limit_is_sent_upstream(self):
        with patch.object(c, '_run_report', return_value=response(['pagePath'], ['sessions'],
                [['/a', 4], ['/b', 2]], count=200)) as request:
            rows = self.fetch(['pagePath'], ['sessions'], limit=2)
        self.assertEqual(len(rows), 2)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.args[2]['limit'], 2)
        c._report_status('test', rows, 0)
        self.assertTrue(c.export_metadata()['report_status']['test']['limited'])

    def test_host_and_organic_filters_are_combined(self):
        with patch.object(c, '_run_report', return_value=response([], ['sessions'], [[4]])) as request:
            self.fetch([], ['sessions'], channel_filter='Organic Search', limit=1)
        filters = request.call_args.args[2]['dimensionFilter']['andGroup']['expressions']
        self.assertEqual({f['filter']['fieldName'] for f in filters},
                         {'hostName', 'sessionDefaultChannelGroup'})

    def test_float_key_events_preserved(self):
        with patch.object(c, '_run_report', return_value=response([], ['keyEvents'], [[1.75]],
                                                        types=['TYPE_FLOAT'])):
            self.assertEqual(self.fetch([], ['keyEvents'], limit=1)[0]['keyEvents'], 1.75)

    def test_invalid_integer_metric_is_rejected(self):
        with self.assertRaises(c.GA4Error):
            c._to_number('sessions', '1.5', 'TYPE_INTEGER')
        with self.assertRaises(c.GA4Error):
            c._to_number('sessions', 'nan', 'TYPE_FLOAT')

    def test_response_schema_is_not_silent_empty(self):
        with patch.object(c, '_run_report', return_value={}), self.assertRaises(c.GA4Error):
            self.fetch(['date'], ['sessions'])

    def test_repeated_pagination_stops(self):
        with patch.object(c, 'PAGE_SIZE', 1), patch.object(c, '_run_report',
            return_value=response(['pagePath'], ['sessions'], [['/a', 4]], count=20)), \
                self.assertRaises(c.GA4Error):
            self.fetch(['pagePath'], ['sessions'], limit=3)

    def test_date_and_threshold_metadata_preserved(self):
        with patch.object(c, '_run_report', return_value=response(['date'], ['sessions'],
            [['20261120', 5]], subjectToThresholding=True, dataLossFromOtherRow=True,
            timeZone='Europe/Moscow', samplingMetadatas=[{'samplesReadCount': '5'}])):
            rows = self.fetch(['date'], ['sessions'])
        c._report_status('dates', rows, 0)
        self.assertEqual(rows[0]['date'], '2026-11-20')
        self.assertTrue(c.export_metadata()['report_status']['dates']['sampled'])
        self.assertTrue(c.export_metadata()['report_status']['dates']['thresholded'])
        self.assertEqual(c.export_metadata()['requests'][0]['response']['metadata']['timeZone'], 'Europe/Moscow')

    def test_unrelated_property_hosts_stop_before_reports(self):
        with patch.object(c, 'authenticate', return_value=None), patch.object(c, 'fetch_report',
            return_value=[{'hostName': 'other.ru', 'sessions': 5}]) as fetch:
            with self.assertRaises(c.GA4Error):
                c.get_all_reports('123', '2026-10-24', '2026-11-20')
        self.assertEqual(fetch.call_count, 1)

    def test_one_failed_report_is_distinct_from_valid_empty(self):
        def fetch(service, property_id, start, end, dims, metrics, **kwargs):
            if dims == ['hostName']:
                return [{'hostName': 'vorota-vam.ru', 'sessions': 1}]
            if dims == ['date']:
                raise c.GA4Error('Provider report failed')
            return []
        with patch.object(c, 'authenticate', return_value=None), \
             patch.object(c, 'fetch_report', side_effect=fetch), contextlib.redirect_stdout(io.StringIO()):
            reports = c.get_all_reports('123', '2026-10-24', '2026-11-20')
        statuses = c.export_metadata()['report_status']
        self.assertEqual(reports['Динамика'], [])
        self.assertEqual(statuses['Динамика']['status'], 'error')
        self.assertEqual(statuses['Каналы']['status'], 'empty')

    def test_summary_uses_period_aggregate_not_daily_user_sum(self):
        rows = run.build_summary({'Динамика': [{'activeUsers': 8}, {'activeUsers': 8}],
                'Органика': [{'sessions': 1}]}, '123', '2026-10-24', '2026-11-20',
                {'period': {'sessions': 20, 'activeUsers': 10}, 'organic': {'sessions': 12}})
        values = {r['Показатель']: r['Значение'] for r in rows}
        self.assertEqual(values['Активные пользователи за период'], 10)
        self.assertEqual(values['Сессии Organic Search'], 12)

    def test_unavailable_totals_remain_unknown(self):
        values = {r['Показатель']: r['Значение'] for r in run.build_summary({}, '123', 'a', 'b', {})}
        self.assertIsNone(values['Сессии за период'])
        self.assertIsNone(values['Сессии Organic Search'])

    def test_saved_gsc_requires_same_property_and_dates(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'gsc.json'
            path.write_text(json.dumps({'site': 'sc-domain:vorota-vam.ru',
                'start_date': '2026-10-24', 'end_date': '2026-11-20', 'complete_run': True,
                'reports': {'Запросы': [{'query': 'a'}, {'query': 'b'}]}}), encoding='utf-8')
            rows, meta = run.load_gsc_snapshot(path, 'sc-domain:vorota-vam.ru', '2026-10-24', '2026-11-20', 1)
            self.assertEqual(rows, [{'query': 'a'}]); self.assertEqual(meta['network_requests'], 0)
            for site, start in [('sc-domain:other.ru', '2026-10-24'), ('sc-domain:vorota-vam.ru', '2026-10-25')]:
                with self.assertRaises(c.GA4Error):
                    run.load_gsc_snapshot(path, site, start, '2026-11-20', 1)

    def test_existing_output_stops_before_network(self):
        with tempfile.TemporaryDirectory() as d, patch.object(c, 'get_all_reports') as api:
            output = Path(d)/'keep.xlsx'; output.write_bytes(b'keep')
            with contextlib.redirect_stdout(io.StringIO()):
                code = run.main(['--property', '123', '--start', '2026-10-24', '--end', '2026-11-20',
                                 '--host', 'vorota-vam.ru', '--output', str(output)])
            self.assertEqual(code, 1); api.assert_not_called(); self.assertEqual(output.read_bytes(), b'keep')

    def test_empty_report_still_has_schema_and_error_status(self):
        with tempfile.TemporaryDirectory() as d:
            output = Path(d)/'test.xlsx'
            to_excel({'Динамика': [], 'Статус отчётов': [{'Отчёт': 'Динамика', 'status': 'error'}]},
                     output, schemas={'Динамика': ['date', 'sessions']})
            wb = load_workbook(output)
            self.assertEqual(list(wb['Динамика'].values), [('date', 'sessions')])
            self.assertEqual(wb['Статус отчётов']['B2'].value, 'error'); wb.close()

    def test_nullable_status_columns_export_with_pandas3(self):
        with tempfile.TemporaryDirectory() as d:
            output = Path(d)/'nullable.xlsx'
            to_excel({'Статус': [{'empty_reason': None, 'rows': 2},
                                 {'empty_reason': 'NO_DATA', 'rows': None}]}, output)
            wb = load_workbook(output)
            self.assertIsNone(wb['Статус']['A2'].value)
            self.assertEqual(wb['Статус']['A3'].value, 'NO_DATA'); wb.close()


if __name__ == '__main__':
    unittest.main()
