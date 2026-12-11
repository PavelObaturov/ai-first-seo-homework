"""Complete local reporting pipeline, explicitly excluding paid SERP acquisition."""
import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime,timezone
from pathlib import Path

from core import build_core,validate_url,normalize_query
from content_audit import analyze_page,RULE_VERSION
from scoring import score
from serp_context import contexts
from snapshot import stable_hash,write_json,previous_run,compare,append_history
from recommend import markdown_report,html_report


def _load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def prepare(url,prepared_input,webmaster_input=None,bundle=None,engines=('google','yandex'),allow_fixture=False):
    validate_url(url)
    doc=_load(prepared_input)
    core=doc.get('core',doc)
    if core.get('url')!=url or not core.get('queries'):
        raise ValueError('Prepared core must contain this exact URL and non-empty queries')
    if webmaster_input:
        wm=_load(webmaster_input)
        if wm.get('source')!='webmaster' or wm.get('provenance',{}).get('exact_page')!=url:
            raise ValueError('Webmaster input is not tied to this exact page')
        outcomes=dict(core['source_status'],webmaster=wm)
        core=build_core(url,outcomes,top=core.get('selection_limit',50),primary_source=core.get('primary_source_for_selection','gsc'))
    page=doc.get('page')
    if page is None:
        # A previous full run can provide core.json; its sibling manifest fixes the HTML association.
        manifest=_load(Path(prepared_input).parent/'manifest.json')
        page=manifest['page']
        page['html_file']=str(Path(prepared_input).parent/'page.html')
    path=Path(page['html_file']).resolve(strict=True)
    if path.stat().st_size>5*1024*1024 or hashlib.sha256(path.read_bytes()).hexdigest()!=page['sha256']:
        raise ValueError('HTML snapshot size/hash mismatch')
    html=path.read_text(encoding='utf-8')
    queries=[row['query'] for row in core['queries']]
    context=contexts(bundle,url,queries,engines,allow_fixture)
    bundle_meta=_load(bundle) if bundle else {}
    result=dict(schema_version=2,url=url,created_at=datetime.now(timezone.utc).isoformat(),
                mode='local_saved_inputs',new_network_requests=0,paid_requests=0,
                source_serp_collection=bundle_meta.get('collection'),
                source_serp_provider=bundle_meta.get('provider'),
                core=core,page=page,engines={},
                fingerprints=dict(page_hash=page['sha256'],core_hash=stable_hash(queries),
                    source_context_hash=stable_hash({name:{k:v for k,v in item.get('provenance',{}).items() if k!='captured_at'} for name,item in core['source_status'].items()}),
                    serp_hash=hashlib.sha256(Path(bundle).read_bytes()).hexdigest() if bundle else None,
                    rules_hash=stable_hash({'version':RULE_VERSION,'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(__file__).parent.glob('*.py')}})))
    for engine,ctx in context.items():
        audit=analyze_page(html,queries,ctx)
        result['engines'][engine]=dict(audit=audit,score=score(audit),serp=ctx)
    return result,html


def make_tables(result):
    tables=[]
    queries=[]
    for query in result['core']['queries']:
        for source in query['sources']:
            measurements=query['measurements'].get(source,[]) or [{}]
            prov=result['core']['source_status'][source].get('provenance',{})
            period=(str(prov.get('start_date',''))+'–'+str(prov.get('end_date',''))) if source=='gsc' else str(prov.get('period',''))
            for measure in measurements:
                measured=[]
                for engine,data in result['engines'].items():
                    coverage=next((row for row in data['serp']['coverage'] if normalize_query(row['keyword'])==query['query']),None)
                    if coverage and coverage['state'] in ('observed','empty'):
                        own=next((row for row in data['serp']['all_rows'] if normalize_query(row['keyword'])==query['query'] and row['url']==result['url']),None)
                        measured.append([query['query'],source+' '+period+' / '+engine,measure.get('impressions'),measure.get('clicks'),own['pos'] if own else 0,own['url'] if own else ''])
                queries.extend(measured or [[query['query'],source+' '+period,measure.get('impressions'),measure.get('clicks'),None,None]])
    tables.append(dict(name='queries',headers=['Запрос','Источник','Показы','Клики','Позиция','URL в выдаче'],rows=queries,
                       note='Позиция и URL относятся к свежему SERP и оставлены пустыми без измерения. GSC: средняя позиция есть только в JSON источника.'))
    champions=[]
    for engine,data in result['engines'].items():
        context=data['serp']
        state='Нет полного сохранённого SERP; платные запросы не выполнялись.' if not context['complete_for_core'] else 'Сохранённая выдача. Свой домен исключён из агрегатов.'
        if context['dataset_kind']=='test_fixture':
            state='Синтетическая учебная выдача; не измерение сайта. '+state
        tables.append(dict(name='highlights_'+engine,headers=['Подсветка','Частота'],rows=[[r['highlight'],r['freq']] for r in context['highlights']],note=state+' Только provider_markup; синтетические совпадения отдельно в JSON.'))
        for label in ('titles','ngrams'):
            headers=['ngram','n','freq']*3
            rows=[[row.get(f'{field}_{n}','') for n in (1,2,3) for field in ('ngram','n','freq')] for row in context[label]]
            tables.append(dict(name=label+'_'+engine,headers=headers,rows=rows,note=state))
        if engine=='google':
            tables.append(dict(name='features_google',headers=['Запрос','Фича','Значение'],rows=[[r['keyword'],r['feature'],r['value']] for r in context['features']],note=state))
        champions.extend(context['url_champions'])
        tables.append(dict(name='snippets_'+engine,headers=['Запрос','Позиция','Домен','URL','Тайтл','Сниппет','Подсветки'],
            rows=[[r['keyword'],r['pos'],r.get('domain') or '',r['url'],r['title'],r.get('snippet') or '',', '.join(r['native_highlights'])] for r in context['all_rows']],note=state+' Это поля живого ответа провайдера, не HTML конкурентов.'))
    champion_rows={}
    for row in champions:
        key=(row['engine'],row['url'])
        item=champion_rows.setdefault(key,[row['engine'],row['url'],row['title'],0])
        item[3]+=row['count']
    tables.append(dict(name='url_champions',headers=['Поисковик','URL','Тайтл','Раз в ТОПе'],rows=list(champion_rows.values()),note='Частота считается отдельно по поисковику. Свой домен исключён.'))
    checks=[]
    from recommend import STATUS
    for engine,data in result['engines'].items():
        for check in data['audit']['checks']:
            checks.append([engine,check['id'],check['name'],STATUS[check['status']],check.get('missing') or '',check['formal_fraction']])
    tables.insert(0,dict(name='Проверки',headers=['Поиск','№','Проверка','Статус','Недостающие данные','Формальная доля'],rows=checks,
        note='Шкала курса. Смысловые выводы требуют чтения. Неизвестные данные не считаются нулём.'))
    return {'url':result['url'],'created_at':result['created_at'],'tables':tables,
            'scores':[{ 'engine':engine,'category':category,'score':data['score'][category]['score'],'unknown_weight':data['score'][category]['unknown_weight']} for engine,data in result['engines'].items() for category in ('A','B','C')],
            'source_note':'HTML: '+str(result['page']['captured_at'])+'. Источники ядра: '+', '.join(result['core']['source_status'])+'. SERP: '+str(result.get('source_serp_provider') or 'нет')+'. Точные периоды, фильтры и стоимость — analysis.json.'}


def publish_report(result,html,target,previous=None,no_snapshot=False,xlsx_exporter=None):
    target=Path(target).resolve()
    if target.exists():
        raise FileExistsError('Report directory already exists; previous run is immutable')
    target.parent.mkdir(parents=True,exist_ok=True)
    previous=None if previous is False else (Path(previous) if previous else previous_run(target.parent,result['url']))
    if previous:
        result['progress']=compare(result,_load(previous))
        result['previous_run']=str(previous)
    staging=Path(tempfile.mkdtemp(prefix=target.name+'.partial-',dir=target.parent))
    try:
        write_json(staging/'analysis.json',result)
        if not no_snapshot:
            write_json(staging/'core.json',result['core'])
            write_json(staging/'score.json',{engine:data['score'] for engine,data in result['engines'].items()})
            write_json(staging/'zones.json',{engine:data['audit']['zones'] for engine,data in result['engines'].items()})
        write_json(staging/'tables.json',make_tables(result))
        if not no_snapshot:
            saved_bytes=Path(result['page']['html_file']).read_bytes()
            if hashlib.sha256(saved_bytes).hexdigest()!=result['page']['sha256']:
                raise ValueError('HTML changed between preparation and snapshot copy')
            (staging/'page.html').write_bytes(saved_bytes)
            (staging/'text.txt').write_text(next(iter(result['engines'].values()))['audit']['zones']['body'],encoding='utf-8')
        (staging/'recommendations.md').write_text(markdown_report(result),encoding='utf-8')
        (staging/'report.html').write_text(html_report(result),encoding='utf-8')
        if xlsx_exporter:
            xlsx_exporter(staging/'tables.json',staging/'report.xlsx')
        else:
            raise RuntimeError('An XLSX exporter must be configured; no silent missing workbook')
        write_json(staging/'manifest.json',dict(schema_version=2,url=result['url'],created_at=result['created_at'],
            page=dict(result['page'],html_file='page.html' if not no_snapshot else result['page']['html_file']),fingerprints=result['fingerprints'],
            files={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in staging.iterdir() if p.is_file()},
            no_history=no_snapshot,website_changed=False,paid_requests=result.get('paid_requests',0),
            new_network_requests=result.get('new_network_requests',0)))
        # Atomic directory rename, with no overwrite of an existing Windows directory.
        staging.rename(target)
    except Exception:
        # Keep the checked absolute partial directory for diagnosis; no recursive deletion.
        raise
    if not no_snapshot:
        append_history(target.parent,dict(directory=str(target),url=result['url'],created_at=result['created_at'],
            fingerprints=result['fingerprints'],scores={engine:{key:data['score'][key]['score'] for key in ('A','B','C')} for engine,data in result['engines'].items()}))
    return target
