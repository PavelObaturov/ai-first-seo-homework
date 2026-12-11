"""Competitor-only statistics, separately for each engine, from a saved bundle."""
import re
from collections import Counter
from statistics import median
from urllib.parse import urlsplit
from bundle_io import read_bundle,digest
from core import normalize_query
from text_miner import snippet_ngrams_wide,title_ngrams_wide,title_lemma_freq,query_highlights,tokenize


def self_domain(url,target):
    try:
        host=(urlsplit(url).hostname or '').rstrip('.').encode('idna').decode().casefold().removeprefix('www.')
        target=(urlsplit(target).hostname or '').rstrip('.').encode('idna').decode().casefold().removeprefix('www.')
        return bool(host and target) and (host==target or host.endswith('.'+target))
    except (ValueError,UnicodeError):
        return False


def contexts(bundle_path,url,queries,engines,allow_fixture=False):
    kind,records=read_bundle(bundle_path) if bundle_path else (None,[])
    if kind=='test_fixture' and not allow_fixture:
        raise ValueError('Synthetic SERP requires --allow-fixture; never treat it as observed site data')
    by_engine={}
    for engine in engines:
        source={normalize_query(row['keyword']):row for row in records if row['engine']==engine}
        chosen=[source[query] for query in queries if query in source]
        missing=[query for query in queries if query not in source or source[query]['state'] not in ('observed','empty')]
        rows,all_rows,features,excluded,paa=[],[],[],0,[]
        for record in chosen:
            if record['state'] not in ('observed','empty'):
                continue
            serp=record['serp']
            for item in serp['organic']:
                native=item.get('highlights') or []
                derived=query_highlights(record['keyword'],item.get('title','')+' '+item.get('snippet','')) if not native else []
                row=dict(item,keyword=record['keyword'],captured_at=record['captured_at'],geo=record['geo'],
                         native_highlights=native,derived_query_matches=derived,
                         highlight_origin='provider_markup' if native else 'derived_query_match' if derived else 'not_observed',
                         own_domain=self_domain(item['url'],url))
                all_rows.append(row)
                if row['own_domain']:
                    excluded+=1
                else:
                    rows.append(row)
            f=serp.get('features',{})
            for question in f.get('paa',[]):
                if question.get('url') and self_domain(question['url'],url):
                    continue
                paa.append(question['question'])
                features.append(dict(keyword=record['keyword'],feature='paa',value=question['question'],source_url=question.get('url')))
            for related in f.get('related_searches',[]):
                features.append(dict(keyword=record['keyword'],feature='related_search',value=related,source_url=None))
            kg=f.get('knowledge_graph',{})
            if not any(self_domain(str(value),url) for value in kg.values() if str(value).startswith(('http://','https://'))):
                for field,value in kg.items():
                    features.append(dict(keyword=record['keyword'],feature='knowledge:'+field,value=value,source_url=None))
        native=Counter(text.casefold() for row in rows for text in row['native_highlights'])
        derived=Counter(text.casefold() for row in rows for text in row['derived_query_matches'])
        titles=title_ngrams_wide([row['title'] for row in rows]).to_dict('records')
        ngrams=snippet_ngrams_wide([row['snippet'] for row in rows]).to_dict('records')
        title_freq=title_lemma_freq([row['title'] for row in rows])
        champions=Counter(row['url'] for row in rows)
        title_by_url={row['url']:row['title'] for row in rows}
        # Never treat synthesized query matches as actual search engine highlights.
        complete=bool(bundle_path) and not missing and bool(rows)
        by_engine[engine]=dict(engine=engine,dataset_kind=kind,complete_for_core=complete,
            bundle_sha256=digest(bundle_path) if bundle_path else None,
            missing_queries=missing,records_covered=len(chosen),own_domain_excluded=excluded,
            rows=rows,all_rows=all_rows,
            coverage=[{key:record.get(key) for key in ('keyword','state','captured_at','geo','requested_depth','error','parse_error')} for record in chosen],
            highlights=[dict(highlight=phrase,freq=count,origin='provider_markup') for phrase,count in native.most_common()],
            derived_highlights=[dict(highlight=phrase,freq=count,origin='derived_query_match') for phrase,count in derived.most_common()],
            top_highlights=[phrase for phrase,_ in native.most_common(20)] or None,
            top_title_lemmas=[row['lemma'] for row in title_freq[:5]] or None,
            top_bigrams=[row['ngram_2'] for row in ngrams if row.get('ngram_2')][:10] or None,
            titles=titles,ngrams=ngrams,features=features,paa_questions=list(dict.fromkeys(paa)) or None,
            url_champions=[dict(url=address,title=title_by_url[address],count=count,engine=engine) for address,count in champions.most_common()],
            median_number_density=median(len(re.findall(r'\b\d+(?:[.,]\d+)?\b',row['snippet']))/max(1,len(tokenize(row['snippet']))) for row in rows) if rows else None,
            limitations=['Statistics use only returned competitor documents; no competitor page HTML was loaded.',
                         'Related searches without source URLs cannot be attributed to a domain.',
                         'Derived matches are separate and never scored as provider highlights.'])
    return by_engine
