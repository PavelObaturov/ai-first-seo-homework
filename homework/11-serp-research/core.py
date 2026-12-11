"""Page-specific core with provenance, separate source metrics and no implicit network."""
import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit


def normalize_query(value):
    return ' '.join(str(value).split()).casefold()


def validate_url(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError('Expected an exact HTTP(S) URL without fragment or credentials')
    return url


def saved_gsc_page_queries(path, url):
    """Use real joint query+page rows. Never join separate aggregate tables."""
    validate_url(url)
    path = Path(path).resolve(strict=True)
    doc = json.loads(path.read_text(encoding='utf-8-sig'))
    reports = doc.get('reports', {})
    candidates = [(name, rows) for name, rows in reports.items()
                  if isinstance(rows, list) and rows and all(isinstance(row,dict) and {'query','page'} <= set(row) for row in rows)]
    if len(candidates) != 1:
        raise ValueError('Need exactly one saved joint query+page report; separate aggregates cannot establish the relationship')
    table_name, rows = candidates[0]
    matches = [row for row in rows if row['page'] == url]
    metrics = []
    seen = set()
    for row in matches:
        query = row['query']
        if not isinstance(query,str) or not normalize_query(query) or query in seen:
            raise ValueError('Invalid or duplicate query row for this exact URL')
        seen.add(query)
        for key in ('impressions','clicks','position','ctr'):
            value = row.get(key)
            if type(value) not in (int,float) or not math.isfinite(value) or value < 0:
                raise ValueError('Invalid GSC metric')
        metrics.append(dict(query=query, impressions=row['impressions'], clicks=row['clicks'],
                            position=row['position'], ctr=row['ctr'], page=url))
    return dict(source='gsc', state='ok' if metrics else 'empty', rows=metrics,
                provenance={'file':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                            'property':doc.get('site'),'start_date':doc.get('start_date'),
                            'end_date':doc.get('end_date'),'timezone':doc.get('date_timezone'),
                            'table':table_name,'table_rows':len(rows),'matched_rows':len(matches),
                            'exact_page':url,'filter':'local equality over joint query+page rows',
                            'source_table_metadata':doc.get('metadata',{}).get('reports',{}).get(table_name),
                            'limited_site_report_not_full_page_core':True})


def manual_queries(path):
    path = Path(path).resolve(strict=True)
    if path.suffix.lower() != '.txt':
        raise ValueError('Current manual input requires UTF-8 TXT, one query per line')
    values = path.read_text(encoding='utf-8-sig').splitlines()
    return dict(source='manual',state='ok',rows=[{'query':query.strip()} for query in values if query.strip()],
                provenance={'file':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                            'no_frequency_invented':True})


def collect_sources(providers):
    """Explicit callables only; tests use fake providers, current CLI only local files."""
    outcomes = {}
    def one(source, provider):
        try:
            result = provider()
            if result.get('source') != source or result.get('state') not in ('ok','empty'):
                raise ValueError('Invalid source response')
            return result
        except Exception as error:
            # Do not stringify provider exceptions: they may carry a token or request URL.
            message=f'[ERROR] {source}: источник не получен; см. тип ошибки и локальные настройки.'
            if type(error).__module__ in ('gsc_client','webmaster_page'):
                message=str(error)
                if source=='gsc' and any(marker in message for marker in ('invalid_grant','RefreshError','HTTP 401')):
                    message='[ERROR] Токен GSC недействителен — запустите authorize.py'
                elif not message.startswith('[ERROR]'):
                    message='[ERROR] '+message
            return dict(source=source,state='error',rows=[],error_type=type(error).__name__,
                        message=message)
    with ThreadPoolExecutor(max_workers=min(3,max(1,len(providers)))) as pool:
        futures = {name:pool.submit(one,name,callback) for name,callback in providers.items()}
        for name, future in futures.items():
            outcomes[name] = future.result()
    return outcomes


def build_core(url, outcomes, top=50, primary_source='gsc'):
    validate_url(url)
    if type(top) is not int or not 1 <= top <= 1000:
        raise ValueError('top must be 1..1000')
    combined = {}
    for source, outcome in outcomes.items():
        if outcome.get('state') not in ('ok','empty'):
            continue
        for row in outcome['rows']:
            key = normalize_query(row['query'])
            if not key:
                continue
            item = combined.setdefault(key, dict(query=key, variants=[],sources=[],measurements={}))
            if row['query'] not in item['variants']:
                item['variants'].append(row['query'])
            if source not in item['sources']:
                item['sources'].append(source)
            measurements = item['measurements'].setdefault(source,[])
            if source != 'manual':
                measurements.append(dict(row))
    if not combined:
        raise ValueError('No page-specific queries or manual list. Source errors/empty data are not a zero core.')
    # Author asks top by impressions. Across services/periods no sum is meaningful.
    # Explicit primary source; retain every measurement separately, use its maximum
    # only as a deterministic selection key when normalized spellings collide.
    def rank(item):
        rows = item['measurements'].get(primary_source,[])
        return (-max((r.get('impressions',0) for r in rows),default=-1),item['query'])
    all_rows = sorted(combined.values(),key=rank)
    return dict(schema_version=1, created_at=datetime.now(timezone.utc).isoformat(),url=url,
                mode='saved_inputs_only', network_requests=0,
                primary_source_for_selection=primary_source,selection_limit=top,
                normalized_queries_available=len(all_rows), selected=len(all_rows[:top]),
                queries=all_rows[:top],unselected_queries=all_rows[top:],source_status=outcomes,
                limitations=['Historical limited input, not a complete current core.',
                             'No search demand is inferred; service metrics and manual queries stay separate.',
                             'Average GSC position is not a fresh fixed-region SERP position.'])
