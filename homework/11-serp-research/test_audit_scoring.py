import copy
import unittest
from content_audit import analyze_page
from scoring import score,A_WEIGHTS,B_WEIGHTS,C_WEIGHTS


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.html='<html><head><title>Откатные ворота с установкой под ключ</title><meta name="description" content="'+('Ворота с установкой. '*8)+'"></head><body><h1>Откатные ворота</h1><p>Откатные ворота — это конструкция для въезда.</p><h2>Как выбрать ворота?</h2><p>Выбор зависит от проёма.</p><script type="application/ld+json">{"@graph":[{"@type":"Organization"}]}</script></body></html>'
        self.queries=['откатные ворота','как выбрать ворота']
        self.ctx=dict(complete_for_core=True,top_highlights=['ворота'],top_title_lemmas=['ворота'],top_bigrams=['откатные ворота'],paa_questions=['Как выбрать ворота?'],median_number_density=0)

    def test_fifteen_unique_checks_and_unknown_without_serp(self):
        result=analyze_page(self.html,self.queries)
        self.assertEqual([row['id'] for row in result['checks']],list(range(1,16)))
        self.assertEqual(result['checks'][4]['status'],'unknown')
        self.assertIsNone(score(result)['overall'])

    def test_jsonld_in_body_and_graph_survive_text_cleanup(self):
        result=analyze_page(self.html,self.queries)
        self.assertIn('Organization',result['schema']['types'])
        self.assertEqual(result['checks'][8]['formal_fraction'],1)
        self.assertNotIn('@graph',result['zones']['body'])

    def test_invalid_schema_is_not_valid(self):
        result=analyze_page(self.html.replace('{"@graph":[{"@type":"Organization"}]}','{broken'),self.queries)
        self.assertEqual(result['checks'][8]['status'],'fail')

    def test_exact_lemma_words_not_substrings(self):
        result=analyze_page('<body>гипсокартон</body>',['картон'])
        self.assertFalse(result['core_phrase_rows'][0]['found'])

    def test_intro_does_not_steal_paragraph_from_next_heading(self):
        html='<body><h1>Ворота</h1><h2>Другая часть</h2><p>Этот абзац не относится к H1.</p></body>'
        result=analyze_page(html,['ворота'])
        self.assertEqual(result['sections'][0]['first_paragraph'],'')

    def test_menu_headings_do_not_count_as_article_headings(self):
        html='<body><nav><h1>Меню</h1></nav><h1>Ворота</h1><p>Текст</p></body>'
        self.assertEqual(analyze_page(html,['ворота'])['h1_count'],1)

    def test_scores_deterministic_and_weights_preserved(self):
        audit=analyze_page(self.html,self.queries,self.ctx)
        self.assertEqual(score(audit),score(copy.deepcopy(audit)))
        self.assertEqual([sum(A_WEIGHTS),sum(B_WEIGHTS),sum(C_WEIGHTS.values())],[100]*3)

    def test_remove_description_loses_exact_applicable_A_weights(self):
        before=analyze_page(self.html,self.queries,self.ctx)
        before['zones']['description']='ворота '+'а'*143
        after=copy.deepcopy(before)
        after['zones']['description']=''
        after['fractions']['description_top3']=0
        self.assertEqual(score(before)['A']['score']-score(after)['A']['score'],30)

    def test_unknown_weights_not_renormalized_or_zero(self):
        result=score(analyze_page(self.html,self.queries))
        self.assertIsNone(result['A']['score'])
        self.assertEqual(result['A']['unknown_weight'],40)
        self.assertEqual(result['A']['possible_range'][1]-result['A']['possible_range'][0],40)

    def test_40_60_rule_bounds(self):
        for words,expected in [(39,0),(40,1),(60,1),(61,0)]:
            html='<body><h1>Ворота</h1><p>'+'ворота '*words+'</p></body>'
            audit=analyze_page(html,['ворота'],self.ctx)
            self.assertEqual(audit['checks'][0]['formal_fraction'],expected)
            self.assertEqual(audit['checks'][0]['status'],'review')

    def test_no_paa_is_unknown_not_perfect_coverage(self):
        context=copy.deepcopy(self.ctx);context['paa_questions']=None
        audit=analyze_page(self.html,self.queries,context)
        self.assertIsNone(audit['checks'][5]['formal_fraction'])

    def test_cards_without_p_are_section_content(self):
        html='<body><h1>Ворота</h1><h2>Конструкция</h2><div>Откатные ворота из стали</div><h2>Контакты</h2><p>Адрес офиса</p></body>'
        audit=analyze_page(html,['откатные ворота'])
        row=audit['sections'][1]
        self.assertIn('Откатные ворота',row['content_text'])
        self.assertNotIn('Адрес офиса',row['content_text'])
        self.assertEqual(row['first_paragraph'],'')
        self.assertTrue(audit['checks'][10]['evidence'][0]['core_lemma_hits'])

    def test_parent_section_includes_child_heading_but_first_p_does_not(self):
        html='<body><h1>Ворота</h1><h2>Выбор</h2><h3>Материал</h3><p>Стальные ворота.</p><h2>Контакты</h2><p>Адрес</p></body>'
        row=analyze_page(html,['ворота'])['sections'][1]
        self.assertIn('Стальные ворота.',row['content_text'])
        self.assertNotIn('Адрес',row['content_text'])
        self.assertEqual(row['first_paragraph'],'')

    def test_section_does_not_count_own_heading_as_its_answer(self):
        row=analyze_page('<body><h1>Ворота</h1><h2>Ворота</h2><h2>Контакты</h2></body>',['ворота'])['sections'][1]
        self.assertEqual(row['content_text'],'')

    def test_section_ignores_comments_and_select_options(self):
        html='<body><h1>Товар</h1><h2>Выбор</h2><!-- ворота --><select><option>ворота</option></select><div>Пояснение</div></body>'
        row=analyze_page(html,['ворота'])['sections'][1]
        self.assertEqual(row['content_text'],'Пояснение')

    def test_nested_local_business_is_an_organization(self):
        html='<body><h1>Ворота</h1><script type="application/ld+json">{"@type":"Service","provider":{"@type":"LocalBusiness","name":"АМВ"}}</script></body>'
        audit=analyze_page(html,['ворота'])
        evidence=audit['checks'][13]['evidence']
        self.assertTrue(evidence['organization'])
        self.assertEqual(evidence['recognized_organization_types'],['LocalBusiness'])
        self.assertFalse(evidence['visible_author_marker'])
        self.assertEqual(audit['checks'][13]['status'],'review')


if __name__=='__main__':
    unittest.main()
