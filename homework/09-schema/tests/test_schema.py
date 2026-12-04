from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

SKILL=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SKILL))
from parser import extract_all_schemas
from validator import validate_schema
from run import check_snapshot


class SchemaAcceptance(unittest.TestCase):
    def setUp(self):
        blocker=patch.object(socket.socket,'connect',side_effect=AssertionError('Network forbidden'))
        blocker.start()
        self.addCleanup(blocker.stop)

    def test_graph_type_list_and_nested_object(self):
        html='<script type="application/ld+json">{"@graph":[{"@type":["Product","Thing"],"name":"Ворота","offers":{"@type":"Offer","price":0,"priceCurrency":"RUB"}}]}</script>'
        objects=extract_all_schemas(html)
        self.assertEqual(len(objects),2)
        self.assertTrue(validate_schema(objects[0])['valid_type'])
        self.assertEqual(validate_schema(objects[1])['required_missing'],'')

    def test_invalid_json_is_not_silent_absence(self):
        errors=[]
        self.assertEqual(extract_all_schemas('<script type="application/ld+json">{broken</script>',errors=errors),[])
        self.assertEqual(errors,['JSONDecodeError'])

    def test_empty_name_is_missing(self):
        for value in [None,'',[],{}]:
            self.assertIn('name',validate_schema({'@type':'Product','name':value})['required_missing'])

    def test_zero_price_is_not_missing(self):
        result=validate_schema({'@type':'Offer','price':0,'priceCurrency':'RUB'})
        self.assertEqual(result['required_missing'],'')

    def test_unknown_property_or_additional_type_not_valid(self):
        self.assertFalse(validate_schema({'@type':'Product','name':'Товар','inventedField':''})['valid'])
        self.assertFalse(validate_schema({'@type':['Product','InventedType'],'name':'Товар'})['valid'])

    def test_missing_snapshot_is_not_no_markup(self):
        parent=SKILL.parents[1]/'tmp'/'schema_2026-11-23'
        parent.mkdir(parents=True,exist_ok=True)
        folder=Path(tempfile.mkdtemp(prefix='test_',dir=parent))
        self.assertTrue(folder.resolve().is_relative_to(parent.resolve()))
        result=check_snapshot({'url':'https://example.org/','status_code':200},folder)
        self.assertEqual(result[0]['status'],'Нет сохранённого HTML')

    def test_failed_http_is_not_no_markup(self):
        result=check_snapshot({'url':'https://example.org/','status_code':404},SKILL)
        self.assertEqual(result[0]['status'],'HTTP неуспешен')

    def test_image_and_time_attributes_are_extracted(self):
        html='<div itemscope itemtype="https://schema.org/Product"><span itemprop="name">Товар</span><img itemprop="image" src="image.jpg"><time itemprop="datePublished" datetime="2026-11-23">Сегодня</time></div>'
        obj=extract_all_schemas(html)[0]
        self.assertEqual(obj['image'],'image.jpg')
        self.assertEqual(obj['datePublished'],'2026-11-23')


if __name__=='__main__':
    unittest.main(verbosity=2)
