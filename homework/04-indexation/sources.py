"""Read saved reports; preserve URL distinctions and evidence dates."""
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
import pandas as pd

def norm(url):
    p=urlsplit(str(url).strip())
    if p.scheme not in ('http','https') or not p.hostname or p.username or p.password:
        raise ValueError('Expected an absolute HTTP(S) URL without credentials')
    host=p.hostname.lower()
    if p.port and (p.scheme,p.port) not in (('http',80),('https',443)):
        host+=':'+str(p.port)
    return urlunsplit((p.scheme,host,p.path or '/',p.query,''))

def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def file_info(path):
    p=Path(path).resolve()
    return {'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}

def input_urls(path,domain,limit):
    p=Path(path)
    if p.suffix.lower()=='.json':
        data=read_json(p)
        if not isinstance(data,list): raise ValueError('Input JSON must be a list')
        values=[x.get('url') if isinstance(x,dict) else x for x in data]
    else:
        df=pd.read_csv(p) if p.suffix.lower()=='.csv' else pd.read_excel(p)
        if 'url' not in df: raise ValueError('Input table needs a url column')
        values=df['url'].dropna().tolist()
    urls=list(dict.fromkeys(norm(v) for v in values))
    if not urls or any(urlsplit(u).hostname!=domain for u in urls):
        raise ValueError('Empty input or URL outside selected hostname')
    return urls[:limit],{'available':len(urls),'selected':min(limit,len(urls)),
                        'limited':len(urls)>limit,**file_info(p)}

def gsc_snapshot(path,domain):
    d=read_json(path)
    if d.get('site') not in ('sc-domain:'+domain,'https://'+domain+'/'):
        raise ValueError('GSC snapshot property mismatch')
    records=d.get('reports',{}).get('Страницы')
    if not isinstance(records,list): raise ValueError('No GSC pages list')
    known={norm(r['page']):r for r in records
           if urlsplit(norm(r['page'])).hostname==domain and r.get('impressions',0)>0}
    return known,{**file_info(path),'property':d['site'],'start_date':d['start_date'],
                  'end_date':d['end_date'],'source_complete':False,
                  'rows_available':len(records),'exact_host_rows':len(known),
                  'meaning':'Historical performance, not current indexing status'}

def yandex_snapshot(path,domain):
    p=Path(path)
    if p.suffix.lower()=='.json':
        records=read_json(p).get('indexation_samples')
        if not isinstance(records,list): raise ValueError('No Yandex indexation_samples')
    else:
        df=pd.read_excel(p).fillna('')
        if 'url' not in df: raise ValueError('No url column in Yandex table')
        records=df.to_dict('records')
    known={}
    for row in records:
        u=norm(row['url'])
        if urlsplit(u).hostname!=domain: raise ValueError('Yandex snapshot host mismatch')
        known.setdefault(u,row)
    return known,{**file_info(p),'rows_available':len(records),'unique_urls':len(known),
                  'duplicate_rows_in_original':len(records)-len(known),'source_complete':False,
                  'meaning':'Presence in saved in-search table; absence is inconclusive'}

def index_status(result):
    if result.get('http_status')!=200: return 'Не установлено'
    verdict=result.get('response',{}).get('inspectionResult',{}).get('indexStatusResult',{}).get('verdict')
    if verdict=='PASS': return 'В индексе по данным Google'
    if verdict in ('FAIL','NEUTRAL'): return 'Не в индексе по данным Google'
    return 'Не установлено'
