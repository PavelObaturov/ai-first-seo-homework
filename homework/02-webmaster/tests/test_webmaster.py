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
import webmaster_client as client
import run as cli


def reply(payload,code=200):
    result=Mock(status_code=code)
    result.json.return_value=payload
    return result


def fixture():
    return [{'text_indicator':{'value':'учебная фраза'},'statistics':[
        {'date':'2026-11-01','field':'IMPRESSIONS','value':100},
        {'date':'2026-11-01','field':'CLICKS','value':4},
        {'date':'2026-11-01','field':'POSITION','value':5},
        {'date':'2026-11-02','field':'IMPRESSIONS','value':300},
        {'date':'2026-11-02','field':'CLICKS','value':26},
        {'date':'2026-11-02','field':'POSITION','value':15},
    ]}]


class WebmasterAcceptance(unittest.TestCase):
    def setUp(self):
        blocker=patch.object(socket.socket,'connect',side_effect=AssertionError('Network forbidden'))
        blocker.start()
        self.addCleanup(blocker.stop)
        parent=SKILL.parents[1]/'tmp'/'webmaster_2026-11-23'
        parent.mkdir(parents=True,exist_ok=True)
        self.folder=Path(tempfile.mkdtemp(prefix='test_',dir=parent))
        self.assertTrue(self.folder.resolve().is_relative_to(parent.resolve()))

    def test_authentication_errors_are_explicit(self):
        for code in [401,403,404]:
            with self.assertRaisesRegex(RuntimeError,str(code)):
                client._check(reply({},code))

    def test_aggregate_uses_impression_weights_and_ctr_of_sums(self):
        row=client.get_popular_queries('fixture','token','id',raw=fixture())[0]
        self.assertEqual(row['impressions'],400)
        self.assertEqual(row['clicks'],30)
        self.assertEqual(row['ctr'],7.5)
        self.assertEqual(row['position'],12.5)

    def test_empty_queries_are_not_fabricated(self):
        self.assertEqual(client.get_popular_queries('fixture','token','id',raw=[]),[])
        self.assertEqual(client.get_query_daily('fixture','token','id',raw=[]),[])

    def test_get_pagination_advances_offsets(self):
        with patch.object(client.requests,'get',side_effect=[reply({'samples':[{'id':1},{'id':2}]}),reply({'samples':[{'id':3}]})]) as request:
            rows=client._paginate('https://fixture.invalid','fixture-token',[],2,'samples')
        self.assertEqual(len(rows),3)
        self.assertEqual([dict(call.kwargs['params'])['offset'] for call in request.call_args_list],[0,2])

    def test_repeated_page_is_not_an_infinite_loop(self):
        with patch.object(client.requests,'get',return_value=reply({'samples':[{'id':1},{'id':2}]})):
            with self.assertRaisesRegex(RuntimeError,'повторяет'):
                client._paginate('https://fixture.invalid','fixture-token',[],2,'samples')

    def test_unexpected_json_shape_is_not_zero_rows(self):
        for payload in [{},[],{'samples':None}]:
            with self.assertRaises(RuntimeError):
                client._items(reply(payload),'samples')

    def test_query_limit_is_sent_to_api_and_stops_at_cap(self):
        metadata={}
        with patch.object(client.requests,'post',return_value=reply({
            'count':4000,'text_indicator_to_statistics':[{'id':i} for i in range(20)]
        })) as request:
            rows=client._fetch_query_analytics('fixture','token','id',limit=20,metadata=metadata)
        self.assertEqual(len(rows),20)
        self.assertEqual(request.call_count,1)
        self.assertEqual(request.call_args.kwargs['json']['limit'],20)
        self.assertFalse(request.call_args.kwargs['allow_redirects'])
        self.assertEqual(metadata,{'provider_available_count':4000,'requests':1,'fetched':20})

    def test_query_cap_controls_last_page_and_offset(self):
        with patch.object(client,'PAGE_QUERIES',2), patch.object(client.requests,'post',side_effect=[
            reply({'text_indicator_to_statistics':[{'id':1},{'id':2}]}),
            reply({'text_indicator_to_statistics':[{'id':3}]})
        ]) as request:
            rows=client._fetch_query_analytics('fixture','token','id',limit=3)
        self.assertEqual(len(rows),3)
        self.assertEqual([(c.kwargs['json']['offset'],c.kwargs['json']['limit'])
                          for c in request.call_args_list],[(0,2),(2,1)])

    def test_provider_ignoring_cap_does_not_create_report(self):
        with patch.object(client.requests,'post',return_value=reply({
            'text_indicator_to_statistics':[{'id':1},{'id':2}]
        })):
            with self.assertRaisesRegex(RuntimeError,'больше записей'):
                client._fetch_query_analytics('fixture','token','id',limit=1)

    def test_redirect_does_not_follow_automatically(self):
        with self.assertRaisesRegex(RuntimeError,'перенаправление'):
            client._check(reply({},302))

    def test_cli_fetches_query_data_once_for_both_sheets(self):
        output=self.folder/'result.xlsx'
        argv=['run.py','--host-id','https:example.org:443','--limit','20','--output',str(output)]
        with patch.object(sys,'argv',argv), patch.object(cli,'load_env',return_value={'YANDEX_WEBMASTER_TOKEN':'offline-fixture','YANDEX_WEBMASTER_USER_ID':'fixture-id'}), patch.object(cli,'_fetch_query_analytics',return_value=fixture()) as fetch, patch.object(cli,'get_indexation_status',return_value=[]), patch.object(cli,'get_external_links',return_value=[]), patch.object(cli,'to_excel') as export, patch.object(Path,'write_text'), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(),0)
        self.assertEqual(fetch.call_count,1)
        self.assertEqual(fetch.call_args.kwargs['limit'],20)
        sheets=export.call_args.args[0]
        self.assertEqual(len(sheets['Запросы']),1)
        self.assertEqual(len(sheets['Запросы по дням']),2)

    def test_existing_output_stops_before_access_or_network(self):
        output=self.folder/'existing.xlsx'
        output.write_bytes(b'fixture existing file')
        with patch.object(sys,'argv',['run.py','--host-id','https:example.org:443','--output',str(output)]), patch.object(cli,'load_env',side_effect=AssertionError('Must stop before reading access')), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                cli.main()
        self.assertEqual(result.exception.code,2)
        self.assertEqual(output.read_bytes(),b'fixture existing file')


if __name__=='__main__':
    unittest.main(verbosity=2)
