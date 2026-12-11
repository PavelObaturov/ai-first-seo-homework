"""Course checklist: observable facts, formal fractions and explicit semantic limits."""
import json
import re
from collections import Counter
from bs4 import BeautifulSoup, Comment, NavigableString
from semantic import _lemmas, check_keywords_in_text
from zones import extract_zones

RULE_VERSION='course11-local-2026-11-24-v2'
QUESTION=re.compile(r'^(как|что|какой|какая|какие|сколько|почему|зачем|когда|где|чем|можно|нужно)\b',re.I)
WORDS=re.compile(r'[а-яёa-z0-9]+',re.I)
DATE=re.compile(r'\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{4}|\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s+\d{4})\b',re.I)


def coverage(text,phrases):
    if not phrases:
        return None,[]
    rows=check_keywords_in_text(text,phrases,strip_stop=False)
    return sum(row['found'] for row in rows)/len(rows) if rows else None,rows


def _schema(soup):
    types,modified,errors,author=set(),[],[],False
    nodes=[]
    for index,tag in enumerate(soup.select('script[type="application/ld+json"]'),1):
        try:
            nodes.append(json.loads(tag.string or tag.get_text()))
        except (TypeError,ValueError):
            errors.append(f'JSON-LD block {index}: invalid JSON')
    while nodes:
        node=nodes.pop()
        if isinstance(node,list):
            nodes.extend(node)
        elif isinstance(node,dict):
            value=node.get('@type',[])
            types.update([value] if isinstance(value,str) else [v for v in value if isinstance(v,str)] if isinstance(value,list) else [])
            if isinstance(node.get('dateModified'),str):
                modified.append(node['dateModified'])
            author=author or bool(node.get('author'))
            nodes.extend(v for v in node.values() if isinstance(v,(dict,list)))
    return dict(types=sorted(types),dateModified=sorted(set(modified)),author_property=author,errors=errors)


def section_rows(soup):
    out=[]
    for heading in soup.find_all(['h1','h2','h3']):
        paragraphs=[]
        for node in heading.next_elements:
            if getattr(node,'name',None) in ('h1','h2','h3'):
                break
            if getattr(node,'name',None)=='p':
                value=node.get_text(' ',strip=True)
                if value:
                    paragraphs.append(value)
        title=heading.get_text(' ',strip=True)
        first=paragraphs[0] if paragraphs else ''
        # Section content can be cards/lists/divs, not only <p>. Include child
        # subsections until the next peer/parent heading, without stealing its text.
        # Keep the literal first <p> separately for the course's paragraph rubric.
        content=[]
        for node in heading.next_elements:
            name=getattr(node,'name',None)
            if name in ('h1','h2','h3','h4','h5','h6') and int(name[1])<=int(heading.name[1]):
                break
            if isinstance(node,NavigableString) and not isinstance(node,Comment) and heading not in node.parents:
                if any(getattr(parent,'name',None) in ('select','input','textarea','button') for parent in node.parents):
                    continue
                value=str(node).strip()
                if value:
                    content.append(value)
        out.append(dict(level=heading.name,heading=title,first_paragraph=first,
                        first_words=len(WORDS.findall(first)),paragraph_text=' '.join(paragraphs),
                        content_text=' '.join(content),
                        is_question=bool(QUESTION.search(title) or title.endswith('?'))))
    return out


def analyze_page(html,queries,context=None):
    raw=BeautifulSoup(html or '', 'html.parser')
    schema=_schema(raw)
    title_tags=raw.find_all('title')
    desc_tags=raw.find_all('meta',attrs={'name':re.compile('^description$',re.I)})
    titles=[tag.get_text(' ',strip=True) for tag in title_tags]
    descriptions=[tag.get('content','') for tag in desc_tags]
    zones=extract_zones(html,clean=True)
    clean=BeautifulSoup(html or '', 'html.parser')
    for tag in clean(['script','style','noscript','nav','header','footer','aside','form','svg','iframe']):
        tag.decompose()
    sections=section_rows(clean)
    h1=[row['heading'] for row in sections if row['level']=='h1']
    body=zones['body']
    query_lemmas=[]
    for query in queries:
        query_lemmas.extend(_lemmas(query,strip_stop=True))
    main_lemma=next(iter(_lemmas(queries[0],strip_stop=True)),None) if queries else None
    context=context or {}
    usable=context.get('complete_for_core',False)
    highlights=context.get('top_highlights') if usable else None
    title_lemmas=context.get('top_title_lemmas') if usable else None
    bigrams=context.get('top_bigrams') if usable else None
    paa=context.get('paa_questions') if usable else None
    core_fraction,core_rows=coverage(body,queries)
    hl_fraction,hl_rows=coverage(body,highlights[:20] if highlights else None)
    paa_fraction,paa_rows=coverage(body,paa)
    title_fraction,_=coverage(zones['title'],title_lemmas[:5] if title_lemmas else None)
    desc_fraction,_=coverage(zones['description'],highlights[:3] if highlights else None)
    bigram_fraction,_=coverage(body,bigrams[:10] if bigrams else None)
    heading_fraction,_=coverage(zones['h2']+' '+zones['h3'],list(dict.fromkeys(query_lemmas)))
    first_h1=next((row for row in sections if row['level']=='h1'),None)
    question_sections=[row for row in sections if row['level'] in ('h2','h3') and row['is_question']]
    question_core=[query for query in queries if QUESTION.search(query)]
    question_core_fraction,question_core_rows=coverage(zones['h2']+' '+zones['h3'],question_core)
    lists=len(clean.find_all(['ul','ol']))
    tables=len(clean.find_all('table'))
    visible_dates=sorted(set(DATE.findall(clean.get_text(' ',strip=True))))
    definitions=[match.group(0) for match in re.finditer(r'[^.!?\n]{2,120}(?:—|–|-)\s*это\s+[^.!?\n]{2,250}',body,re.I)]
    definitions=[text for text in definitions if set(_lemmas(text,True))&set(query_lemmas)]
    h2_sections=[row for row in sections if row['level']=='h2']
    self_contained=[dict(heading=row['heading'],core_lemma_hits=sorted(set(_lemmas(row['content_text'],True))&set(query_lemmas))) for row in h2_sections]
    comparative=any(re.search(r'\b(vs|сравнен\w*|лучше)\b',query,re.I) for query in queries)
    checks=[]
    def add(number,name,fraction,evidence,semantic=False,reason=None,applicable=True):
        status=('not_applicable' if not applicable else 'unknown' if fraction is None else 'review' if semantic else 'pass' if fraction==1 else 'fail')
        checks.append(dict(id=number,name=name,status=status,formal_fraction=fraction,
                           evidence=evidence,semantic_review_required=semantic,
                           missing=reason if fraction is None else None,
                           meaning='Формальная проверка по заданию курса; не доказательство ранжирования'))
    first_hl=coverage(first_h1['first_paragraph'],highlights[:20] if highlights else None)[0] if first_h1 else None
    add(1,'Прямой ответ в начале',None if first_hl is None else float(bool(first_h1 and 40<=first_h1['first_words']<=60 and first_hl==1)),
        {'first_after_h1':first_h1,'highlight_coverage':first_hl},True,'Нужны подсветки ТОПа; смысл ответа требует оценки')
    add(2,'Ответы под вопросными H2/H3',sum(40<=row['first_words']<=60 for row in question_sections)/len(question_sections) if question_sections else None,
        question_sections,True,'Вопросные секции не обнаружены; необходимость и смысл ответа не установлены')
    add(3,'Списки и таблицы по формату ТОПа',None,{'page_lists':lists,'page_tables':tables},True,'Нужны HTML страниц ТОПа; сниппеты не доказывают формат перечисления')
    add(4,'Description как сниппет',None if desc_fraction is None else float(140<=len(zones['description'])<=160)*desc_fraction,
        {'chars':len(zones['description']),'top3_highlight_coverage':desc_fraction},True,'Нужны подсветки ТОПа')
    add(5,'Подсветки в тексте',hl_fraction,hl_rows,False,'Нет полного сопоставимого набора подсветок')
    add(6,'Покрытие PAA',paa_fraction,paa_rows,True,'Нет наблюдённых вопросов PAA; это не доказательство отсутствия потребности')
    add(7,'Вопросные запросы ядра в заголовках',question_core_fraction,question_core_rows,True,'Вопросных запросов в имеющемся ядре нет',applicable=bool(question_core))
    faq_pairs=[row for row in question_sections if row['first_paragraph']]
    add(8,'FAQ-блок',float(len(faq_pairs)>=2),{'question_answer_pairs':faq_pairs,'minimum_pairs_local_interpretation':2},True)
    add(9,'Schema.org JSON-LD',float(bool(schema['types']) and not schema['errors']),schema)
    add(10,'Определения «X — это…»',float(bool(definitions)),definitions,True)
    add(11,'Самодостаточные H2-секции',sum(bool(row['core_lemma_hits']) for row in self_contained)/len(self_contained) if self_contained else None,
        self_contained,True,'H2-секции не найдены')
    number_density=len(re.findall(r'\b\d+(?:[.,]\d+)?\b',body))/max(1,len(WORDS.findall(body)))
    median=context.get('median_number_density') if usable else None
    add(12,'Конкретика и цифры относительно сниппетов',None if median is None else float(number_density>=median),
        {'page_number_density':number_density,'serp_snippet_median':median},True,'Нет сопоставимых сниппетов ТОПа')
    add(13,'Видимая дата и dateModified',float(bool(visible_dates) and bool(schema['dateModified'])),
        {'visible_dates':visible_dates,'dateModified':schema['dateModified']},True)
    visible_author=bool(clean.select('[rel="author"], [itemprop="author"], .author, .author-info'))
    # LocalBusiness explicitly inherits Organization (https://schema.org/LocalBusiness).
    # This small supported mapping is not a complete Schema.org subtype resolver.
    organization_types=sorted(set(schema['types'])&{'Organization','LocalBusiness'})
    add(14,'Автор/организация и сведения об авторе',float(bool(schema['author_property'] or organization_types) and visible_author),
        {'schema_author':schema['author_property'],'organization':bool(organization_types),
         'recognized_organization_types':organization_types,'visible_author_marker':visible_author},True)
    add(15,'Сравнительные таблицы',float(tables>0) if comparative else None,
        {'comparison_queries':comparative,'tables':tables},True,'В имеющемся ядре нет сравнения',applicable=comparative)
    return dict(rule_version=RULE_VERSION,zones=zones,title_count=len(titles),description_count=len(descriptions),
                h1_count=len(h1),sections=sections,schema=schema,checks=checks,
                core_phrase_rows=core_rows,main_lemma=main_lemma,
                main_lemma_rule='Наша явная трактовка: первая значимая лемма первого запроса выбранного ядра',
                fractions=dict(core=core_fraction,highlights=hl_fraction,title_top5=title_fraction,
                               description_top3=desc_fraction,bigrams=bigram_fraction,headings=heading_fraction),
                limitations=['HTML tag cleanup is heuristic; CSS visibility/JS were not checked.',
                             'Lemma matches do not prove a substantive answer. Review statuses require reading.',
                             'Course numeric thresholds are a teaching rubric, not search engine rules.',
                             'FAQ minimum2 and regex author/date/definition rules are our disclosed implementation choices.',
                             'Section content includes cards/lists/divs and child headings; first_paragraph still means a literal <p>.',
                             'Organization subtype mapping currently recognizes LocalBusiness only, not the full Schema.org hierarchy.'])
