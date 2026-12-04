import contextlib
import io
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from openpyxl import load_workbook
import topvisor_client as c
import run
from exporter import to_excel, load_sheet, merge_rows


def reply(data, status=200):
    return Mock(status_code=status, json=lambda: data)


class TopvisorTests(unittest.TestCase):
    def setUp(self):
        c.configure(max_requests=50, keyword_limit=2)

    def test_write_endpoint_rejected_before_network(self):
        with patch.object(c.requests, 'post') as post, self.assertRaises(c.TopvisorError):
            c._post('positions_2/checker/go', {}, 'test', '1')
        post.assert_not_called()

    def test_http200_error_is_not_success_and_text_is_not_echoed(self):
        with patch.object(c.requests, 'post', return_value=reply(
            {'errors': [{'code': 53, 'string': 'fake-sensitive-value'}]})):
            with self.assertRaises(c.TopvisorError) as error:
                c._post('projects_2/projects', {}, 'test', '1')
        self.assertEqual(error.exception.codes, ('53',))
        self.assertNotIn('fake-sensitive', str(error.exception))

    def test_field_probe_does_not_swallow_authorization(self):
        with patch.object(c, '_post', side_effect=c.TopvisorError('auth', [53])), self.assertRaises(c.TopvisorError):
            c._fields_ok('1', ['target'], 'test', '1')

    def test_field_probe_can_reject_unsupported_format(self):
        with patch.object(c, '_post', side_effect=c.TopvisorError('field', [2003])):
            self.assertFalse(c._fields_ok('1', ['target'], 'test', '1'))

    def test_missing_result_is_not_empty_account(self):
        with patch.object(c.requests, 'post', return_value=reply({})), self.assertRaises(c.TopvisorError):
            c._post('projects_2/projects', {}, 'test', '1')

    def test_request_budget_and_no_redirect(self):
        c.configure(1, 2)
        with patch.object(c.requests, 'post', return_value=reply({'result': []})) as post:
            c._post('projects_2/projects', {}, 'test', '1')
            with self.assertRaises(c.TopvisorError): c._post('projects_2/projects', {}, 'test', '1')
        self.assertEqual(post.call_count, 1)
        self.assertFalse(post.call_args.kwargs['allow_redirects'])

    def test_exact_domain_match_and_ambiguous_project(self):
        projects=[{'project_id': 1, 'site': 'not-vorota-vam.ru'},
                  {'project_id': 2, 'site': 'https://www.vorota-vam.ru/'}]
        self.assertEqual(run._resolve_project(projects,None,'vorota-vam.ru'),[projects[1]])
        with self.assertRaises(SystemExit):
            run._resolve_project(projects+[{'project_id':3,'site':'vorota-vam.ru'}],None,'vorota-vam.ru')

    def test_region_index_is_not_replaced_by_region_key(self):
        raw=[{'id':1,'site':'site.ru','searchers':[{'name':'Yandex','key':0,
             'regions':[{'index':4,'key':213,'name':'Москва'}]}]}]
        with patch.object(c,'_post',return_value=raw):
            item=c.get_projects('test','1')[0]
        self.assertEqual((item['region_index'],item['region_key']),(4,213))

    def test_history_upstream_keyword_limit_and_measured_not_found(self):
        result={'keywords':[{'name':'a','positionsData':{'2026-11-20:1:4':{'position':'--'}}}]}
        with patch.object(c,'_post',return_value=result) as post:
            rows=c._history_window('1',4,'2026-11-20','2026-11-20','test','1',None)
        self.assertIsNone(rows[0]['position'])
        self.assertEqual(post.call_args.args[1]['limit'],2)
        self.assertEqual(post.call_args.args[1]['regions_indexes'],[4])

    def test_missing_position_is_not_not_found(self):
        with patch.object(c,'_post',return_value={'keywords':[{'name':'a',
            'positionsData':{'2026-11-20:1:4':{}}}]}), self.assertRaises(c.TopvisorError):
            c._history_window('1',4,'2026-11-20','2026-11-20','test','1',None)

    def test_missing_observation_stays_blank_and_not_found_stays_dashes(self):
        rows=[{'date':'2026-11-20','keyword':'a','position':None,'url':''},
              {'date':'2026-11-19','keyword':'b','position':5,'url':''}]
        wide={r['keyword']:r for r in c.positions_wide(rows)}
        self.assertEqual(wide['a']['2026-11-20'],'--')
        self.assertEqual(wide['a']['2026-11-19'],'')

    def test_zero_frequency_is_not_replaced_by_one(self):
        self.assertEqual(c._visibility({'a':1,'b':100},{'a':0,'b':2}),10)

    def test_corrupt_history_does_not_become_empty(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'bad.xlsx';path.write_bytes(b'not an excel file')
            with self.assertRaises(Exception): load_sheet(path,'Позиции по дням')

    def test_merge_uses_project_identity(self):
        old=[{'project_id':'1','date':'2026-11-20','keyword':'a','position':5}]
        new=[{'project_id':'2','date':'2026-11-20','keyword':'a','position':3}]
        self.assertEqual(len(merge_rows(old,new,('project_id','date','keyword'))),2)

    def test_existing_export_is_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'keep.xlsx';path.write_bytes(b'keep')
            with self.assertRaises(FileExistsError): to_excel({'a':[]},path)
            self.assertEqual(path.read_bytes(),b'keep')

    def test_missing_config_stops_before_network(self):
        with tempfile.TemporaryDirectory() as d, patch.object(run,'get_projects') as api, \
                self.assertRaises(SystemExit) as error:
            run.main(['--list-projects','--config',str(Path(d)/'.env')])
        api.assert_not_called();self.assertIn('TOPVISOR_API_KEY',str(error.exception))

    def test_full_project_export_preserves_two_engines_and_accumulates_to_new_file(self):
        project=[{'project_id':1,'site':'site.ru','searcher':engine,'searcher_key':sk,
                  'region_index':idx,'region_key':213,'region_name':'Москва'}
                 for engine,sk,idx in [('Yandex',0,4),('Google',1,5)]]
        with tempfile.TemporaryDirectory() as d:
            first=Path(d)/'first.xlsx';second=Path(d)/'second.xlsx'
            args=SimpleNamespace(region_index=None,date1='2026-11-19',date2='2026-11-19',
                limit=1,competitors=False,output=str(first),history=None)
            def positions(*unused,**kw):
                return [{'date':args.date2,'keyword':'a','position':5,'url':'https://site.ru/a'}]
            with patch.object(run,'get_keywords',return_value=[{'keyword':'a','group_id':1,'target_url':''}]), \
                 patch.object(run,'get_groups',return_value={1:'g'}), \
                 patch.object(run,'get_positions',side_effect=positions), contextlib.redirect_stdout(io.StringIO()):
                run.run_project(project,args,'test','1')
                before=first.read_bytes()
                args.output=str(second);args.history=str(first);args.date2='2026-11-20'
                run.run_project(project,args,'test','1')
            self.assertEqual(first.read_bytes(),before)
            rows=load_sheet(second,'Позиции по дням')
            self.assertEqual(len(rows),4)
            self.assertEqual({r['searcher'] for r in rows},{'Yandex','Google'})
            self.assertEqual({str(r['project_id']) for r in rows},{'1'})
            wb=load_workbook(second)
            self.assertIn('Сводка Yandex',wb.sheetnames)
            self.assertIn('Сводка Google',wb.sheetnames);wb.close()


if __name__=='__main__': unittest.main()
