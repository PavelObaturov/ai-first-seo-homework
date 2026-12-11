import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from openpyxl import load_workbook

import analyze_entities_v1 as a
import topic_entities as t


def entity(name,salience,kind='OTHER',mentions=1):
    return {'name':name,'type':kind,'salience':salience,'mentions':[{}]*mentions,'metadata':{}}


class NLPTests(unittest.TestCase):
    def test_default_cli_is_local_and_does_not_load_credentials(self):
        output=io.StringIO()
        with patch.object(a,'load_skill_environment') as config,patch.object(a,'sdk') as sdk:
            with contextlib.redirect_stdout(output):code=a.main(['--text','Яндекс открыл офис в Москве'])
        self.assertEqual(code,0);self.assertEqual(json.loads(output.getvalue())['network_requests'],0)
        config.assert_not_called();sdk.assert_not_called()

    def test_direct_function_does_not_transmit_without_execute(self):
        with patch.object(a,'sdk') as sdk,self.assertRaises(RuntimeError):a.analyze_entities('text')
        sdk.assert_not_called()

    def test_unicode_characters_not_utf8_bytes_determine_units(self):
        plan=a.input_plan('😀'*1001)
        self.assertEqual(plan['estimated_entity_analysis_units'],2)
        self.assertEqual(plan['utf8_bytes'],4004)
        self.assertNotIn('content',plan)

    def test_over_budget_stops_before_sdk(self):
        with patch.object(a,'sdk') as sdk,self.assertRaises(ValueError):
            a.analyze_entities('a'*1001,execute=True,max_units=1)
        sdk.assert_not_called()

    def test_saved_version_count_and_salience_are_validated(self):
        data={'api_version':'v1','entities_count':1,'entities':[entity('ворота',0.3)]}
        a.validate_saved_response(data)
        for changes in [{'api_version':'v2'},{'entities_count':2},{'entities':[entity('ворота',float('nan'))]}]:
            with self.assertRaises(ValueError):a.validate_saved_response({**data,**changes})

    def test_lemma_preserves_spaces_and_hyphens_separately(self):
        self.assertEqual(t.lemma_key('хирург-имплантолог высшей категории'),'хирург-имплантолог высокий категория')
        self.assertEqual(len(t.lemma_key('откатные ворота').split()),2)
        self.assertNotIn('-',t.lemma_key('откатные ворота'))

    def test_merge_adds_forms_but_does_not_modify_raw_source(self):
        data={'api_version':'v1','entities_count':3,'entities':[
            entity('ворота',0.2,mentions=2),entity('воротами',0.1),entity('100',0.3,'NUMBER')]}
        before=copy.deepcopy(data);rows=t.merge(data)
        self.assertEqual(len(rows),1);self.assertAlmostEqual(rows[0]['salience'],0.3)
        self.assertEqual(rows[0]['forms'],2);self.assertEqual(rows[0]['mentions'],3)
        self.assertEqual(data,before)

    def test_legacy_live_serp_and_cloud_helpers_are_deferred(self):
        with self.assertRaises(RuntimeError):t.serp_urls('ворота')
        with self.assertRaises(RuntimeError):t.analyze('text',Path('unused.json'))

    def test_offline_report_preserves_author_response_and_denominator(self):
        data={'api_version':'v1','entities_count':2,'entities':[entity('ворота',0.3),entity('100',0.2,'NUMBER')]}
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'source.json';source.write_text(json.dumps(data),encoding='utf-8')
            output=Path(d)/'out.xlsx'
            with contextlib.redirect_stdout(io.StringIO()):t.main(['test','--entities-json',str(source),'--out',str(output)])
            result=json.loads(output.with_suffix('.json').read_text(encoding='utf-8'))
            self.assertEqual(result['source_response'],data)
            self.assertAlmostEqual(result['context']['original_salience_sum'],0.5)
            self.assertAlmostEqual(result['context']['merged_salience_sum'],0.3)
            wb=load_workbook(output,data_only=True)
            self.assertEqual(wb['Сущности']['E2'].value,100)
            self.assertEqual(wb.sheetnames,['Сущности','Источники','Методика','Контекст']);wb.close()

    def test_existing_result_is_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            output=Path(d)/'keep.xlsx';output.write_bytes(b'keep')
            with self.assertRaises(ValueError):t.main(['--entities-json','missing.json','--out',str(output)])
            self.assertEqual(output.read_bytes(),b'keep')

    def test_real_sdk_serialization_keeps_metadata_mentions_offsets(self):
        sdk=a.sdk()
        entity=sdk.Entity(name='Яндекс',type_=sdk.Entity.Type.ORGANIZATION,salience=0.4,
            metadata={'mid':'/example'},mentions=[sdk.EntityMention(
                text=sdk.TextSpan(content='Яндекс',begin_offset=3),type_=sdk.EntityMention.Type.PROPER)])
        result=a.entity_to_dict(entity)
        self.assertEqual(result['metadata'],{'mid':'/example'})
        self.assertEqual(result['mentions'][0]['text']['begin_offset'],3)
        self.assertEqual(result['mentions'][0]['type'],'PROPER')
        self.assertIsNone(result['sentiment']);self.assertAlmostEqual(result['salience'],0.4)

    def test_explicit_cloud_function_makes_one_v1_call_with_retry_disabled(self):
        sdk=a.sdk();client=Mock()
        client.analyze_entities.return_value=sdk.AnalyzeEntitiesResponse(
            entities=[sdk.Entity(name='Яндекс',type_=sdk.Entity.Type.ORGANIZATION,salience=0.4)],language='ru')
        with tempfile.TemporaryDirectory() as d:
            key=Path(d)/'placeholder.json';key.write_text('{}',encoding='utf-8')
            with patch.dict(a.os.environ,{'GOOGLE_APPLICATION_CREDENTIALS':str(key)}), \
                 patch.object(sdk,'LanguageServiceClient',return_value=client):
                result=a.analyze_entities('Яндекс',execute=True,max_units=1)
        self.assertEqual(result['api_version'],'v1');self.assertEqual(result['entities_count'],1)
        self.assertEqual(client.analyze_entities.call_count,1)
        self.assertIsNone(client.analyze_entities.call_args.kwargs['retry'])
        self.assertEqual(client.analyze_entities.call_args.kwargs['request']['encoding_type'],sdk.EncodingType.UTF32)


if __name__=='__main__':unittest.main()
