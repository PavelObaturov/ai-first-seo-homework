import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from pipeline import prepare,make_tables,publish_report
from serp_context import contexts
from snapshot import compare,previous_run
from recommend import html_report


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.url='https://example.com/a/'
        self.html='<html><head><title>Ворота</title></head><body><h1>Ворота</h1><p>Ворота — это въездная конструкция.</p></body></html>'
        self.page=self.root/'page.html';self.page.write_text(self.html,encoding='utf-8')
        self.input=self.root/'input.json'
        self.input.write_text(json.dumps(dict(core=dict(url=self.url,queries=[dict(query='ворота',sources=['manual'],measurements={'manual':[]})],source_status={'manual':dict(source='manual',state='ok',rows=[dict(query='ворота')],provenance={})}),
            page=dict(html_file=str(self.page),sha256=hashlib.sha256(self.page.read_bytes()).hexdigest(),captured_at='2026-11-23T00:00:00+03:00',source_kind='http_snapshot')),ensure_ascii=False),encoding='utf-8')

    def tearDown(self):
        self.temp.cleanup()

    def result(self):
        return prepare(self.url,self.input)

    def bundle(self):
        xml='<yandexsearch><response><results><doc><url>https://example.com/a/</url><title><hlword>Самоподтверждение</hlword></title></doc><doc><url>https://other.example/b</url><title>Чужие ворота</title><passages><passage>Ворота для въезда</passage></passages></doc></results></response></yandexsearch>'
        path=self.root/'serp.xml';path.write_text(xml,encoding='utf-8')
        bundle=self.root/'bundle.json'
        bundle.write_text(json.dumps(dict(schema_version=1,dataset_kind='test_fixture',records=[dict(keyword='ВОРОТА',engine='google',geo=dict(loc=1,country=2,language='ru'),captured_at='2026-11-23T00:00:00+03:00',requested_depth=2,complete=True,raw_xml=[dict(file=path.name,page=1,sha256=hashlib.sha256(path.read_bytes()).hexdigest())])])),encoding='utf-8')
        return bundle

    def test_no_serp_leaves_both_engines_unknown(self):
        result,_=self.result()
        self.assertEqual(set(result['engines']),{'google','yandex'})
        for data in result['engines'].values():
            self.assertIsNone(data['score']['overall'])
            self.assertFalse(data['serp']['complete_for_core'])

    def test_fixture_requires_explicit_label_and_own_domain_excluded(self):
        bundle=self.bundle()
        with self.assertRaisesRegex(ValueError,'Synthetic'):
            contexts(bundle,self.url,['ворота'],['google'])
        result=contexts(bundle,self.url,['ворота'],['google'],True)['google']
        self.assertTrue(result['complete_for_core'])
        self.assertEqual(result['own_domain_excluded'],1)
        self.assertEqual(len(result['rows']),1)
        self.assertEqual(result['highlights'],[])
        self.assertTrue(result['derived_highlights'])

    def test_fixture_warning_and_exact_page_position_in_report(self):
        result,_=prepare(self.url,self.input,bundle=self.bundle(),engines=['google'],allow_fixture=True)
        self.assertIn('Выдача синтетическая',html_report(result))
        tables=make_tables(result)['tables']
        queries=next(table for table in tables if table['name']=='queries')
        self.assertEqual(queries['rows'][0][4:],[1,self.url])
        highlights=next(table for table in tables if table['name']=='highlights_google')
        self.assertIn('Синтетическая',highlights['note'])

    def test_report_contract_tables_present_even_when_data_unknown(self):
        result,_=self.result()
        tables={table['name']:table for table in make_tables(result)['tables']}
        expected={'queries','highlights_google','highlights_yandex','titles_google','titles_yandex','ngrams_google','ngrams_yandex','features_google','url_champions','snippets_google','snippets_yandex','Проверки'}
        self.assertEqual(set(tables),expected)
        self.assertEqual(tables['queries']['rows'][0][4:], [None,None])
        self.assertEqual(len(tables['Проверки']['rows']),30)

    def test_changed_html_fails_provenance(self):
        self.page.write_text('tampered',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'hash'):
            self.result()

    def test_history_new_run_preserves_previous(self):
        result,html=self.result()
        def fake_export(tables,output):
            output.write_bytes(b'unit-test-only-not-real-xlsx')
        first=self.root/'runs/first'
        publish_report(result,html,first,xlsx_exporter=fake_export)
        previous=(first/'analysis.json').read_bytes()
        self.assertEqual(previous_run(first.parent,self.url),first/'analysis.json')
        with self.assertRaises(FileExistsError):
            publish_report(result,html,first,xlsx_exporter=fake_export)
        second=self.root/'runs/second'
        publish_report(copy.deepcopy(result),html,second,xlsx_exporter=fake_export)
        self.assertEqual((first/'analysis.json').read_bytes(),previous)
        history=json.loads((first.parent/'history.json').read_text(encoding='utf-8'))
        self.assertEqual(len(history['runs']),2)

    def test_export_failure_keeps_old_report_and_no_success_history(self):
        result,html=self.result()
        def fail(*args):
            raise RuntimeError('Exporter unavailable')
        target=self.root/'runs/failure'
        with self.assertRaises(RuntimeError):
            publish_report(result,html,target,xlsx_exporter=fail)
        self.assertFalse(target.exists())
        self.assertFalse((target.parent/'history.json').exists())

    def test_no_snapshot_does_not_append_history(self):
        result,html=self.result()
        def fake(tables,out):out.write_bytes(b'test-only')
        target=self.root/'dry'
        publish_report(result,html,target,no_snapshot=True,xlsx_exporter=fake)
        self.assertFalse((self.root/'history.json').exists())
        self.assertFalse((target/'page.html').exists())
        self.assertFalse((target/'core.json').exists())

    def test_snapshot_preserves_bytes_and_frozen_core_replays(self):
        raw=self.html.encode('utf-8')+b'\r\n<!-- mixed -->\n'
        self.page.write_bytes(raw)
        doc=json.loads(self.input.read_text(encoding='utf-8'))
        doc['page']['sha256']=hashlib.sha256(raw).hexdigest()
        self.input.write_text(json.dumps(doc,ensure_ascii=False),encoding='utf-8')
        result,html=self.result()
        def fake(tables,out):out.write_bytes(b'test-only')
        target=self.root/'byte_snapshot'
        publish_report(result,html,target,xlsx_exporter=fake)
        self.assertEqual((target/'page.html').read_bytes(),raw)
        replay,_=prepare(self.url,target/'core.json')
        self.assertEqual(replay['fingerprints']['page_hash'],result['fingerprints']['page_hash'])

    def test_changed_comparison_basis_is_not_a_numeric_improvement(self):
        result,_=self.result();after=copy.deepcopy(result)
        for data in result['engines'].values():
            data['score']['A']['score']=72
        for data in after['engines'].values():
            data['score']['A']['score']=75
        self.assertEqual(compare(after,result)['engines']['google']['scores']['A']['delta'],3)
        after['fingerprints']['serp_hash']='different SERP'
        self.assertIsNone(compare(after,result)['engines']['google']['scores']['A']['delta'])

    def test_html_source_escaped(self):
        result,_=self.result()
        result['engines']['google']['audit']['zones']['title']='<script>alert(1)</script>'
        text=html_report(result)
        self.assertNotIn('<script>alert(1)</script>',text)
        self.assertIn('&lt;script&gt;',text)


if __name__=='__main__':unittest.main()
