"""
Клиент Google Analytics 4 (Data API v1beta + Admin API v1beta).
Только реальный API, мок-режима нет.

Отчёты (runReport в разных разрезах):
- Динамика — по дням
- Каналы, Источники — откуда трафик
- Страницы, Входные страницы — что смотрят и куда приходят
- Органика — входные страницы органического поиска (для SEO)
- События, Устройства, География

Авторизация: сначала существующий пользовательский token.json;
service_account.json — только если пользовательского токена нет.
"""

from pathlib import Path
import json
import math
import os
import tempfile
from datetime import datetime

SCOPES = ["https://www.googleapis.com/auth/analytics.readonly"]
PAGE_SIZE = 100000  # строк за один runReport (макс. у API — 250 000)

# (имя вкладки, dimensions, metrics, фильтр по каналу или None)
REPORTS = [
    ("Динамика", ["date"],
     ["sessions", "activeUsers", "newUsers", "screenPageViews", "keyEvents"], None),
    ("Каналы", ["sessionDefaultChannelGroup"],
     ["sessions", "activeUsers", "keyEvents", "engagementRate"], None),
    ("Источники", ["sessionSource", "sessionMedium"],
     ["sessions", "activeUsers", "keyEvents"], None),
    ("Страницы", ["pagePath"],
     ["screenPageViews", "activeUsers", "averageSessionDuration"], None),
    ("Входные страницы", ["landingPage"],
     ["sessions", "activeUsers", "keyEvents", "bounceRate"], None),
    ("Органика", ["landingPage"],
     ["sessions", "activeUsers", "keyEvents"], "Organic Search"),
    ("События", ["eventName"],
     ["eventCount", "activeUsers"], None),
    ("Устройства", ["deviceCategory"],
     ["sessions", "activeUsers", "engagementRate"], None),
    ("География", ["country"],
     ["sessions", "activeUsers"], None),
]

_RATIO_METRICS = {"engagementRate", "bounceRate"}  # доли 0..1
_FLOAT_METRICS = {"averageSessionDuration"} | _RATIO_METRICS


class GA4Error(RuntimeError):
    pass

_TRACE=[]
_STATUS={}
_TOTALS={}
_HOSTS=[]

def configure(hostnames):
    global _TRACE,_STATUS,_TOTALS,_HOSTS
    _TRACE=[]; _STATUS={}; _TOTALS={}; _HOSTS=list(dict.fromkeys(hostnames))
    if not _HOSTS or any(not h or any(c in h for c in '/:@') for h in _HOSTS):
        raise GA4Error('Specify exact expected hostnames')

def save_private_json(path,content):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    json.loads(content)
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
            temporary=Path(f.name); f.write(content)
        os.replace(temporary,path)
    finally:
        if temporary and temporary.exists(): temporary.unlink()

def export_metadata():
    return {'host_filter':_HOSTS,'report_status':_STATUS,'period_totals':_TOTALS,
            'requests':_TRACE,'scope':SCOPES}

def authenticate(config_dir,api='analyticsdata',version='v1beta',scopes=None):
    from googleapiclient.discovery import build
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google_auth_httplib2 import AuthorizedHttp
    import httplib2
    config_dir=Path(config_dir); token_path=config_dir/'token.json'
    scopes=scopes or SCOPES
    if token_path.exists():
        creds=Credentials.from_authorized_user_file(str(token_path),scopes)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request()); save_private_json(token_path,creds.to_json())
    elif (config_dir/'service_account.json').exists():
        from google.oauth2 import service_account
        creds=service_account.Credentials.from_service_account_file(
            str(config_dir/'service_account.json'),scopes=scopes)
    else:
        raise GA4Error('No GA4 credentials; GSC token is not a GA4 token')
    return build(api,version,http=AuthorizedHttp(creds,http=httplib2.Http(timeout=30)),
                 cache_discovery=False)


def list_properties(config_dir):
    """Все ресурсы GA4, доступные аккаунту: [(property_id, аккаунт, название), ...]"""
    service = authenticate(config_dir, api="analyticsadmin")
    out, page_token, seen_tokens = [], None, set()
    while True:
        resp = service.accountSummaries().list(
            pageSize=200, pageToken=page_token).execute()
        for acc in resp.get("accountSummaries", []):
            for prop in acc.get("propertySummaries", []):
                out.append((prop["property"].split("/")[1],
                            acc.get("displayName", ""),
                            prop.get("displayName", "")))
        page_token = resp.get("nextPageToken")
        if page_token in seen_tokens or len(seen_tokens)>=5:
            raise GA4Error("Admin API pagination repeated or exceeded five pages")
        seen_tokens.add(page_token)
        if not page_token:
            break
    return out


def _report_status(name,rows,before):
    trace=_TRACE[before:]
    last=trace[-1]['response'] if trace else {}
    metadata=last.get('metadata',{})
    all_metadata=[t['response'].get('metadata',{}) for t in trace]
    _STATUS[name]={'status':'ok' if rows else 'empty','rows':len(rows),
                   'provider_row_count':last.get('rowCount'),
                   'limited':bool(last.get('rowCount',0)>len(rows)),
                   'sampled':any(m.get('samplingMetadatas') for m in all_metadata),
                   'thresholded':any(m.get('subjectToThresholding') for m in all_metadata),
                   'data_loss_other':any(m.get('dataLossFromOtherRow') for m in all_metadata),
                   'time_zone':metadata.get('timeZone'), 'empty_reason':metadata.get('emptyReason')}

def get_all_reports(property_id,start_date,end_date,config_dir=None,limit=100):
    service=authenticate(config_dir)
    reports={}
    before=len(_TRACE)
    hosts=fetch_report(service,property_id,start_date,end_date,['hostName'],['sessions'],
                       limit=50,apply_host_filter=False)
    reports['Хосты ресурса']=hosts
    _report_status('Хосты ресурса',hosts,before)
    if not any(r.get('hostName') in _HOSTS for r in hosts):
        raise GA4Error('Expected host not observed in GA4 data for this period')
    for key,channel in [('period',None),('organic','Organic Search')]:
        before=len(_TRACE)
        try:
            rows=fetch_report(service,property_id,start_date,end_date,[],
                              ['sessions','activeUsers','screenPageViews','keyEvents'],
                              channel_filter=channel,limit=1)
            _TOTALS[key]=rows[0] if rows else None
            _report_status('Итоги '+key,rows,before)
        except Exception as error:
            _TOTALS[key]=None
            _STATUS['Итоги '+key]={'status':'error','error_type':type(error).__name__}
    for name,dims,metrics,channel in REPORTS:
        before=len(_TRACE)
        try:
            reports[name]=fetch_report(service,property_id,start_date,end_date,dims,metrics,
                                        channel_filter=channel,limit=limit)
            _report_status(name,reports[name],before)
            print(name+': '+str(len(reports[name]))+' rows',flush=True)
        except Exception as error:
            reports[name]=[]
            _STATUS[name]={'status':'error','rows':None,'error_type':type(error).__name__}
            print(name+': unavailable ('+type(error).__name__+')',flush=True)
    return reports

def fetch_report(service,property_id,start_date,end_date,dimensions,metrics,
                 channel_filter=None,limit=100,apply_host_filter=True):
    if limit is None or limit<1: raise GA4Error('An explicit positive row limit is required')
    rows=[]; offset=0; seen=set()
    while len(rows)<limit:
        want=min(PAGE_SIZE,limit-len(rows))
        body={'dateRanges':[{'startDate':start_date,'endDate':end_date}],
              'dimensions':[{'name':d} for d in dimensions],
              'metrics':[{'name':m} for m in metrics],'limit':want,'offset':offset,
              'returnPropertyQuota':True}
        if dimensions==['date']:
            body['orderBys']=[{'dimension':{'dimensionName':'date'}}]
        elif dimensions:
            body['orderBys']=[{'metric':{'metricName':metrics[0]},'desc':True}]
        filters=[]
        if channel_filter:
            filters.append({'filter':{'fieldName':'sessionDefaultChannelGroup',
                'stringFilter':{'value':channel_filter,'matchType':'EXACT'}}})
        if apply_host_filter and _HOSTS:
            filters.append({'filter':{'fieldName':'hostName',
                                     'inListFilter':{'values':_HOSTS,'caseSensitive':False}}})
        if filters: body['dimensionFilter']=filters[0] if len(filters)==1 else {'andGroup':{'expressions':filters}}
        resp=_run_report(service,property_id,body)
        _TRACE.append({'property':property_id,'request':body,'response':resp})
        if not isinstance(resp,dict) or not isinstance(resp.get('metricHeaders'),list):
            raise GA4Error('Unexpected runReport schema')
        batch=resp.get('rows',[])
        if not isinstance(batch,list) or len(batch)>want: raise GA4Error('Invalid/oversized report batch')
        fingerprint=json.dumps(batch,sort_keys=True)
        if batch and fingerprint in seen: raise GA4Error('Repeated GA4 page')
        seen.add(fingerprint)
        types={h['name']:h.get('type') for h in resp['metricHeaders']}
        if [h['name'] for h in resp['metricHeaders']]!=metrics:
            raise GA4Error('Metric header order mismatch')
        if [h['name'] for h in resp.get('dimensionHeaders',[])]!=dimensions:
            raise GA4Error('Dimension header order mismatch')
        for item in batch:
            dims=item.get('dimensionValues',[]); vals=item.get('metricValues',[])
            if len(dims)!=len(dimensions) or len(vals)!=len(metrics): raise GA4Error('Report row width mismatch')
            row={}
            for dim,v in zip(dimensions,dims):
                value=v.get('value','')
                if dim=='date': value=datetime.strptime(value,'%Y%m%d').date().isoformat()
                row[dim]=value
            for met,v in zip(metrics,vals):
                row[met]=_to_number(met,v.get('value'),types.get(met))
            rows.append(row)
        offset+=len(batch)
        if len(batch)<want or (isinstance(resp.get('rowCount'),int) and offset>=resp['rowCount']):
            break
    return rows


def _run_report(service, property_id, body):
    """Один запрос к Data API с понятными ошибками."""
    from googleapiclient.errors import HttpError
    try:
        return service.properties().runReport(
            property=f"properties/{property_id}", body=body).execute()
    except HttpError as e:
        if e.resp.status == 403:
            raise RuntimeError(
                f"403 — нет доступа к properties/{property_id}. Проверь ID ресурса "
                f"(python run.py --list-properties) и что в Google Cloud включён "
                f"Google Analytics Data API.") from e
        if e.resp.status == 404:
            raise RuntimeError(f"404 — ресурс properties/{property_id} не найден.") from e
        raise


def _to_number(metric,value,metric_type=None):
    number=float(value)
    if not math.isfinite(number): raise GA4Error('Non-finite metric value')
    if metric_type=='TYPE_INTEGER' and number.is_integer(): return int(number)
    if metric_type=='TYPE_INTEGER' and not number.is_integer():
        raise GA4Error('Non-integral integer metric')
    if metric_type is None and metric not in _FLOAT_METRICS and number.is_integer():
        return int(number)
    return number

# --- Связка с GSC: поисковые запросы -------------------------------------

GSC_SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]
GSC_PAGE_SIZE = 25000


def get_gsc_queries(property_id, start_date, end_date, config_dir, gsc_config_dir,
                    site=None, limit=None):
    """
    Если у GA4-ресурса есть «пара» в GSC — выгружает поисковые запросы.
    site=None → авто-поиск: хосты ресурса из GA4 сверяются со списком сайтов GSC.
    Возвращает (site_url | None, [строки]).
    """
    gsc = authenticate(gsc_config_dir, api="searchconsole", version="v1",
                       scopes=GSC_SCOPES)

    if site is None:
        ga = authenticate(config_dir)
        hosts = [r["hostName"] for r in fetch_report(
            ga, property_id, start_date, end_date, ["hostName"], ["sessions"])]
        sites = {s["siteUrl"] for s in
                 gsc.sites().list().execute().get("siteEntry", [])}
        for host in hosts:
            h = host.removeprefix("www.")
            for cand in (f"sc-domain:{h}", f"https://{h}/",
                         f"https://www.{h}/", f"http://{h}/"):
                if cand in sites:
                    site = cand
                    break
            if site:
                break
        if site is None:
            return None, []

    rows, start_row = [], 0
    while limit is None or len(rows) < limit:
        body = {"startDate": start_date, "endDate": end_date,
                "dimensions": ["query"], "rowLimit": min(GSC_PAGE_SIZE,limit-len(rows)) if limit else GSC_PAGE_SIZE,
                "startRow": start_row}
        resp = gsc.searchanalytics().query(siteUrl=site, body=body).execute()
        batch = resp.get("rows", [])
        if not batch:
            break
        for r in batch:
            rows.append({"query": r["keys"][0],
                         "clicks": r.get("clicks", 0),
                         "impressions": r.get("impressions", 0),
                         "ctr": round(r.get("ctr", 0), 4),
                         "position": round(r.get("position", 0), 1)})
        start_row += len(batch)
        if len(batch) < body["rowLimit"]:
            break
    return site, (rows if limit is None else rows[:limit])
