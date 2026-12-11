"""Offline checks of literal lemma coverage, not search ranking effects."""
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from semantic import check_keywords_in_text
from ngrams import analyze_zones
from zones import extract_zones
from fetcher import html_to_text


class TextAnalysisAcceptance(unittest.TestCase):
    def setUp(self):
        blocker=patch.object(socket.socket,'connect',side_effect=AssertionError('Network forbidden'))
        blocker.start()
        self.addCleanup(blocker.stop)

    def test_whole_words_and_inflection(self):
        rows=check_keywords_in_text('Панели и гипсокартон',['панель','картон'])
        self.assertEqual([r['found'] for r in rows],[True,False])

    def test_adjacent_repetitions_are_counted(self):
        row=check_keywords_in_text('ворота ворота ворота',['ворота'])[0]
        self.assertEqual(row['count'],3)

    def test_overlapping_phrase_windows(self):
        row=check_keywords_in_text('ворота ворота ворота',['ворота ворота'])[0]
        self.assertEqual(row['count'],2)

    def test_strict_retains_prepositions_but_still_uses_lemmas(self):
        text='Купить утеплитель в Уфе'
        self.assertTrue(check_keywords_in_text(text,['купить утеплитель уфа'])[0]['found'])
        self.assertFalse(check_keywords_in_text(text,['купить утеплитель уфа'],strip_stop=False)[0]['found'])
        self.assertTrue(check_keywords_in_text(text,['купить утеплитель в уфа'],strip_stop=False)[0]['found'])

    def test_clean_removes_menu_from_heading_and_anchor_zones(self):
        html='<html><head><title>Заголовок</title></head><body><nav><h2>Меню</h2><a href="/">Ссылка</a></nav><main><h1>Ворота</h1><p>Основной текст</p></main><footer>Подвал</footer></body></html>'
        zones=extract_zones(html,clean=True)
        self.assertEqual(zones['title'],'Заголовок')
        self.assertNotIn('Меню',zones['h2'])
        self.assertNotIn('Ссылка',zones['links'])
        self.assertNotIn('Подвал',zones['body'])
        self.assertNotIn('Заголовок',zones['body'])
        self.assertEqual(html_to_text(html,clean=True),zones['body'])

    def test_title_does_not_fabricate_body_occurrence(self):
        zones=extract_zones('<html><head><title>Электропривод</title></head><body><p>Ворота</p></body></html>')
        report=analyze_zones(zones,['электропривод'],min_freq=1,strict=True)
        row=report['keywords'][0]
        self.assertEqual(row['count'],0)
        self.assertEqual(row['zones']['title'],1)

    def test_ngram_counts_agree_with_frequency_dictionary(self):
        report=analyze_zones(extract_zones('<body>ворота ворота ворота</body>'),['ворота'],min_freq=1)
        self.assertEqual(report['unigrams'][0]['count'],3)
        self.assertEqual(report['dict_unigrams'][0]['count'],3)
        self.assertEqual(report['raw']['body'],'ворота ворота ворота')


if __name__=='__main__':
    unittest.main(verbosity=2)
