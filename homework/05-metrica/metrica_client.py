"""
Клиент Яндекс.Метрика API (Reporting / Stat API v1).
Только реальный API, мок-режима нет: без токена run.py останавливается с ошибкой.
Выгрузка полная: все отчёты по строкам забираются постранично (offset), без лимитов.
"""

from datetime import date, timedelta

import requests
import json

STAT_API = "https://api-metrika.yandex.net/stat/v1/data"
TIMEOUT = 60
PAGE = 10000  # строк за один запрос (макс. у API — 100 000)


def _headers(token):
    return {"Authorization": f"OAuth {token}"}


_CTX = None
_LAST_COMPLETE = False

def configure(end_date, days=28, limit=100, request_budget=50):
    global _CTX
    end=date.fromisoformat(end_date)
    if not 1<=days<=366 or not 1<=limit<=10000 or request_budget<1:
        raise ValueError('Invalid period, row limit or request budget')
    _CTX={'end':end,'start':end-timedelta(days=days-1),'limit':limit,
          'request_budget':request_budget,'calls':[],'raw':[]}

def _stat(token, params):
    if _CTX is None: raise RuntimeError('Configure an explicit date range before API calls')
    if len(_CTX['calls'])>=_CTX['request_budget']: raise RuntimeError('API request budget reached')
    r=requests.get(STAT_API,headers=_headers(token),params=params,timeout=(10,30),allow_redirects=False)
    if r.status_code!=200: raise RuntimeError('Metrica HTTP '+str(r.status_code)+'; no successful empty report')
    data=r.json()
    if not isinstance(data,dict) or not isinstance(data.get('data'),list) or not isinstance(data.get('totals'),list):
        raise RuntimeError('Unexpected Metrica response schema')
    metric_count=len(params['metrics'].split(','))
    dimension_count=len(params.get('dimensions','').split(',')) if params.get('dimensions') else 0
    if len(data['totals'])!=metric_count: raise RuntimeError('Unexpected totals width')
    for row in data['data']:
        if len(row.get('metrics',[]))!=metric_count or len(row.get('dimensions',[]))!=dimension_count:
            raise RuntimeError('Unexpected metric/dimension width')
    meta={'date1':params.get('date1'),'date2':params.get('date2'),
          'dimensions':params.get('dimensions',''),'metrics':params['metrics'],
          'filters':params.get('filters'),'offset':params.get('offset'),
          'requested_limit':params.get('limit'),'returned_rows':len(data['data']),
          'provider_total_rows':data.get('total_rows'),
          'sampled':data.get('sampled'),'sample_share':data.get('sample_share'),
          'sample_size':data.get('sample_size'),'sample_space':data.get('sample_space'),
          'data_lag':data.get('data_lag')}
    _CTX['calls'].append(meta); _CTX['raw'].append({'request':dict(params),'response':data})
    return data

def _stat_all(token, params):
    global _LAST_COMPLETE
    if _CTX is None: raise RuntimeError('Configure the client first')
    out=[]; offset=1; fingerprints=set(); _LAST_COMPLETE=False
    while len(out)<_CTX['limit']:
        page=dict(params); want=min(PAGE,_CTX['limit']-len(out))
        page.update(limit=want,offset=offset)
        data=_stat(token,page); rows=data['data']
        if len(rows)>want: raise RuntimeError('Provider ignored row limit')
        fingerprint=json.dumps(rows,sort_keys=True,ensure_ascii=False)
        if rows and fingerprint in fingerprints: raise RuntimeError('Repeated Metrica page')
        fingerprints.add(fingerprint); out.extend(rows)
        total=data.get('total_rows')
        if not rows or len(rows)<want or (isinstance(total,int) and len(out)>=total):
            _LAST_COMPLETE=not isinstance(total,int) or len(out)>=total
            break
        offset+=len(rows)
    return out

def export_metadata():
    return {'start_date':_CTX['start'].isoformat(),'end_date':_CTX['end'].isoformat(),
            'row_limit':_CTX['limit'],'request_budget':_CTX['request_budget'],
            'api_calls':_CTX['calls'],'raw_reports':_CTX['raw']}

def _month_periods(months):
    """Список (первый день, последний день) для последних `months` месяцев по возрастанию."""
    y, m = _CTX['end'].year, _CTX['end'].month
    out = []
    for _ in range(months):
        first = date(y, m, 1)
        nxt = date(y + (m == 12), (m % 12) + 1, 1)
        out.append((first, nxt - timedelta(days=1)))
        m -= 1
        if m == 0:
            m, y = 12, y - 1
    return list(reversed(out))


def get_visits_by_url(counter_id, token, days=30):
    """Визиты по посадочным URL: pageviews, users, bounce_rate, duration."""
    rows = []
    for it in _stat_all(token, {
        "ids": counter_id, "dimensions": "ym:s:startURL",
        "metrics": "ym:s:pageviews,ym:s:users,ym:s:bounceRate,ym:s:avgVisitDurationSeconds",
        "date1": _CTX["start"].isoformat(), "date2": _CTX["end"].isoformat(), "sort": "-ym:s:pageviews",
    }):
        m = it.get("metrics", [0, 0, 0, 0])
        rows.append({"url": it["dimensions"][0].get("name"),
                     "pageviews": int(m[0]), "users": int(m[1]),
                     "bounce_rate": round(m[2], 1), "duration": round(m[3], 1)})
    return rows


def get_monthly_trend(counter_id, token, months=12):
    """Тренд по месяцам: pageviews, users."""
    rows = []
    for first, last in _month_periods(months):
        tot = _stat(token, {
            "ids": counter_id, "metrics": "ym:s:pageviews,ym:s:users",
            "date1": first.isoformat(), "date2": min(last, _CTX["end"]).isoformat(),
        }).get("totals", [0, 0])
        rows.append({"month": first.strftime("%Y-%m"), "date1": first.isoformat(),
                     "date2": min(last, _CTX["end"]).isoformat(),
                     "pageviews": int(tot[0]), "users": int(tot[1])})
    return rows


def get_goals(counter_id, token, goal_id=1, days=30):
    """Достижения целей по дням (сумма по всем целям)."""
    rows = []
    for it in _stat_all(token, {
        "ids": counter_id, "dimensions": "ym:s:date", "metrics": "ym:s:sumGoalReachesAny",
        "date1": _CTX["start"].isoformat(), "date2": _CTX["end"].isoformat(), "sort": "ym:s:date",
    }):
        m = it.get("metrics", [0])
        rows.append({"date": it["dimensions"][0].get("name"), "goal_reaches": int(m[0])})
    return rows


def get_traffic_sources(counter_id, token, days=30):
    """Распределение по источникам трафика: визиты, пользователи, отказы."""
    rows = []
    for it in _stat_all(token, {
        "ids": counter_id, "dimensions": "ym:s:trafficSource",
        "metrics": "ym:s:visits,ym:s:users,ym:s:bounceRate",
        "date1": _CTX["start"].isoformat(), "date2": _CTX["end"].isoformat(), "sort": "-ym:s:visits",
    }):
        m = it.get("metrics", [0, 0, 0])
        rows.append({"source": it["dimensions"][0].get("name"),
                     "visits": int(m[0]), "users": int(m[1]), "bounce_rate": round(m[2], 1)})
    return rows


def get_search_phrases(counter_id, token, days=30):
    """Поисковые фразы (запросы) с визитами. В Метрике выборка неполная — часть скрыта."""
    rows = []
    for it in _stat_all(token, {
        "ids": counter_id, "dimensions": "ym:s:searchPhrase", "metrics": "ym:s:visits,ym:s:users",
        "date1": _CTX["start"].isoformat(), "date2": _CTX["end"].isoformat(), "sort": "-ym:s:visits",
    }):
        m = it.get("metrics", [0, 0])
        rows.append({"phrase": it["dimensions"][0].get("name"),
                     "visits": int(m[0]), "users": int(m[1])})
    return rows


def get_by_device(counter_id, token, days=30):
    """Отказы и трафик по типам устройств (desktop / mobile / tablet)."""
    rows = []
    for it in _stat_all(token, {
        "ids": counter_id, "dimensions": "ym:s:deviceCategory",
        "metrics": "ym:s:visits,ym:s:users,ym:s:bounceRate",
        "date1": _CTX["start"].isoformat(), "date2": _CTX["end"].isoformat(), "sort": "-ym:s:visits",
    }):
        m = it.get("metrics", [0, 0, 0])
        rows.append({"device": it["dimensions"][0].get("name"),
                     "visits": int(m[0]), "users": int(m[1]), "bounce_rate": round(m[2], 1)})
    return rows


def get_geography(counter_id, token, days=30):
    """География визитов по городам: визиты, пользователи, отказы."""
    rows = []
    for it in _stat_all(token, {
        "ids": counter_id, "dimensions": "ym:s:regionCity",
        "metrics": "ym:s:visits,ym:s:users,ym:s:bounceRate",
        "date1": _CTX["start"].isoformat(), "date2": _CTX["end"].isoformat(), "sort": "-ym:s:visits",
    }):
        m = it.get("metrics", [0, 0, 0])
        rows.append({"city": it["dimensions"][0].get("name"),
                     "visits": int(m[0]), "users": int(m[1]), "bounce_rate": round(m[2], 1)})
    return rows


def _visits_by_url(counter_id, token, days, filt=None):
    params = {"ids": counter_id, "dimensions": "ym:s:startURL", "metrics": "ym:s:visits",
              "date1": _CTX["start"].isoformat(), "date2": _CTX["end"].isoformat(), "sort": "-ym:s:visits"}
    if filt:
        params["filters"] = filt
    rows=_stat_all(token,params)
    return {it['dimensions'][0]['name']:int(it['metrics'][0]) for it in rows},_LAST_COMPLETE

def get_session_length_by_url(counter_id,token,days=30):
    total,_=_visits_by_url(counter_id,token,days)
    over1,complete1=_visits_by_url(counter_id,token,days,'ym:s:visitDuration>60')
    over3,complete3=_visits_by_url(counter_id,token,days,'ym:s:visitDuration>180')
    rows=[]
    for url,v in sorted(total.items(),key=lambda item:-item[1]):
        o1=over1.get(url,0 if complete1 else None)
        o3=over3.get(url,0 if complete3 else None)
        rows.append({'url':url,'visits':v,'over_1min':o1,
                     'share_1min_%':round(o1/v*100,1) if v and o1 is not None else None,
                     'over_3min':o3,
                     'share_3min_%':round(o3/v*100,1) if v and o3 is not None else None})
    return rows


def _period_totals(counter_id, token, date1, date2):
    """Ключевые тоталы за период (+ органика отдельным запросом)."""
    t = _stat(token, {
        "ids": counter_id,
        "metrics": "ym:s:visits,ym:s:users,ym:s:pageviews,ym:s:sumGoalReachesAny,ym:s:bounceRate,ym:s:avgVisitDurationSeconds",
        "date1": date1, "date2": date2,
    }).get("totals", [0] * 6)
    org = _stat(token, {
        "ids": counter_id, "metrics": "ym:s:visits",
        "filters": "ym:s:trafficSource=='organic'", "date1": date1, "date2": date2,
    }).get("totals", [0])
    return {"Визиты": int(t[0]), "Посетители": int(t[1]), "Просмотры": int(t[2]),
            "Органические визиты": int(org[0]), "Достижения целей": int(t[3]),
            "Отказы, %": round(t[4], 1), "Ср. время, сек": round(t[5], 1)}


def get_summary(counter_id, token, days=30):
    """Сводка: текущий период vs предыдущий такой же длины, с дельтами."""
    end = _CTX["end"]
    start = end - timedelta(days=days - 1)
    p_end = start - timedelta(days=1)
    p_start = p_end - timedelta(days=days - 1)
    cur = _period_totals(counter_id, token, start.isoformat(), end.isoformat())
    prev = _period_totals(counter_id, token, p_start.isoformat(), p_end.isoformat())

    rows = []
    for k in cur:
        c, p = cur[k], prev[k]
        pct = round((c - p) / p * 100, 1) if p else None
        arrow = "нет базы сравнения" if p == 0 else ("без изменения" if c == p else ("рост" if c > p else "снижение"))
        rows.append({"Метрика": k, "Текущий период": c, "Прошлый период": p, "Δ %": pct, "Тренд": arrow})
    return rows
