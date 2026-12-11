"""Immutable runs, explicit comparisons and an atomic local history index."""
import hashlib
import json
import os
import tempfile
from pathlib import Path


def stable_hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def write_json(path,value):
    with Path(path).open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
        stream.write('\n')


def compare(current,previous):
    if current['url']!=previous['url']:
        raise ValueError('Cannot compare different page URLs')
    keys=('core_hash','serp_hash','rules_hash','source_context_hash')
    changed=[key for key in keys if current['fingerprints'].get(key)!=previous['fingerprints'].get(key)]
    out=dict(basis_changed=changed,comparison_isolates_page_input=not changed,
             page_changed=current['fingerprints']['page_hash']!=previous['fingerprints']['page_hash'],
             interpretation='Comparison of saved inputs and formal scores, not proof of an SEO effect.',engines={})
    for engine,now in current['engines'].items():
        before=previous['engines'].get(engine)
        if before is None:
            out['engines'][engine]={'state':'new_engine'}
            continue
        deltas={}
        for category in ('A','B','C'):
            a,b=before['score'][category]['score'],now['score'][category]['score']
            deltas[category]=dict(before=a,after=b,delta=round(b-a,6) if a is not None and b is not None and not changed else None,
                                  reason='Changed comparison basis or incomplete scores' if changed or a is None or b is None else None)
        previous_found={row['keyword'] for row in before['audit']['core_phrase_rows'] if row['found']}
        current_found={row['keyword'] for row in now['audit']['core_phrase_rows'] if row['found']}
        out['engines'][engine]=dict(scores=deltas,newly_found=sorted(current_found-previous_found),
            no_longer_found=sorted(previous_found-current_found),
            title={'before':before['audit']['zones']['title'],'after':now['audit']['zones']['title']},
            h1={'before':before['audit']['zones']['h1'],'after':now['audit']['zones']['h1']})
    return out


def previous_run(parent,url):
    path=Path(parent)/'history.json'
    if not path.exists():
        return None
    history=json.loads(path.read_text(encoding='utf-8'))
    for entry in reversed(history.get('runs',[])):
        target=Path(entry['directory'])/'analysis.json'
        if entry.get('url')==url and target.is_file():
            return target
    return None


def append_history(parent,record):
    parent=Path(parent)
    path=parent/'history.json'
    lock=parent/'.history.lock'
    descriptor=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    temporary=None
    try:
        os.close(descriptor)
        data=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'schema_version':1,'runs':[]}
        if any(row['directory']==record['directory'] for row in data['runs']):
            raise ValueError('Run is already in history')
        data['runs'].append(record)
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=parent,delete=False) as stream:
            json.dump(data,stream,ensure_ascii=False,indent=2,allow_nan=False)
            temporary=Path(stream.name)
        os.replace(temporary,path)
    finally:
        lock.unlink(missing_ok=True)
        if temporary is not None:
            temporary.unlink(missing_ok=True)
