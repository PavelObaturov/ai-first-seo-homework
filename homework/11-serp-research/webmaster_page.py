"""Bounded readonly query+exact-URL request. No path substring fallback."""
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

import requests
from dotenv import dotenv_values
from core import validate_url


class WebmasterPageError(RuntimeError):
    pass


def request_body(url, limit=500, offset=0):
    validate_url(url)
    if type(limit) is not int or not 1<=limit<=500:
        raise ValueError('Webmaster page limit must be1..500')
    if type(offset) is not int or not 0<=offset<=2147483647:
        raise ValueError('Webmaster offset must be a nonnegative int32')
    parsed=urlsplit(url)
    # Host is bound by the API endpoint. Query Analytics URL values are paths,
    # as verified by the saved URL-output control, not absolute page URLs.
    exact_path=(parsed.path or '/')+('?' + parsed.query if parsed.query else '')
    return dict(offset=offset,limit=limit,device_type_indicator='ALL',search_location='WEB_LOCATION',
                text_indicator='QUERY',filters={'text_filters':[
                    {'text_indicator':'URL','operation':'TEXT_MATCH','value':exact_path}]})


def parse_response(payload,url,body):
    items=payload.get('text_indicator_to_statistics') if isinstance(payload,dict) else None
    if not isinstance(items,list) or len(items)>body['limit']:
        raise WebmasterPageError('Unexpected bounded Webmaster response schema')
    rows,seen,dates=[],set(),set()
    for item in items:
        indicator=item.get('text_indicator',{})
        query=indicator.get('value')
        if indicator.get('type')!='QUERY' or not isinstance(query,str) or not query.strip() or query in seen:
            raise WebmasterPageError('Invalid/duplicate QUERY indicator')
        seen.add(query)
        daily={}
        for stat in item.get('statistics',[]):
            day,field,value=stat.get('date'),stat.get('field'),stat.get('value')
            if not day or type(value) not in (float,int) or not math.isfinite(value) or value<0:
                raise WebmasterPageError('Invalid daily Webmaster metric')
            if field in daily.setdefault(day,{}):
                raise WebmasterPageError('Duplicate daily metric')
            daily[day][field]=value
            dates.add(day)
        impressions=sum(day.get('IMPRESSIONS',0) for day in daily.values())
        clicks=sum(day.get('CLICKS',0) for day in daily.values())
        weighted=[(day['POSITION'],day.get('IMPRESSIONS',0)) for day in daily.values() if 'POSITION' in day]
        denominator=sum(weight for _,weight in weighted)
        rows.append(dict(query=query,page=url,impressions=impressions,clicks=clicks,
                         position=sum(position*weight for position,weight in weighted)/denominator if denominator else None,
                         ctr=clicks/impressions if impressions else None,daily=daily,
                         popular_complementary_indicator=item.get('popular_complementary_indicator')))
    count=payload.get('count')
    return dict(source='webmaster',state='ok' if rows else 'empty',rows=rows,
                provenance=dict(exact_page=url,filter='Host-bound URL TEXT_MATCH path+query; QUERY output',
                    url_value_representation='host-relative path',url_filter_value=body['filters']['text_filters'][0]['value'],
                    captured_at=datetime.now(timezone.utc).isoformat(),request_body=body,
                    observed_dates=sorted(dates),provider_available_count=count,query_analytics_requests=1,
                    limit_reached=len(items)==body['limit'],period='Provider rolling window; see observed_dates',
                    search_location='WEB_LOCATION',region_filter='all',device='ALL',
                    limitations='popular_complementary_indicator is only the most frequent paired URL, not a full query+URL table.',
                    documentation='https://yandex.ru/dev/webmaster/doc/ru/reference/host-query-analytics'))


def collect_webmaster(config,url,host_id,limit=500,session=None,offset=0):
    body=request_body(url,limit,offset)
    parsed=urlsplit(url)
    expected=f'{parsed.scheme}:{parsed.hostname}:{parsed.port or (443 if parsed.scheme=="https" else 80)}'
    if expected!=host_id:
        raise ValueError('host_id must match the exact page origin')
    values=dotenv_values(config)
    token,user=values.get('YANDEX_WEBMASTER_TOKEN'),values.get('YANDEX_WEBMASTER_USER_ID')
    if not token or not user or not str(user).isdigit():
        raise WebmasterPageError('Missing existing Webmaster token/user configuration')
    endpoint=f'https://api.webmaster.yandex.net/v4/user/{user}/hosts/{quote(host_id,safe="")}/query-analytics/list'
    transport=session or requests
    try:
        response=transport.post(endpoint,headers={'Authorization':f'OAuth {token}'},json=body,timeout=30,allow_redirects=False)
    except requests.RequestException:
        raise WebmasterPageError('Webmaster network request failed; no retry performed') from None
    if response.status_code!=200:
        messages={401:'[ERROR] Токен Вебмастера истёк — обновите YANDEX_TOKEN',
                  403:'[ERROR] Вебмастер: недостаточно прав для запроса',
                  400:'[ERROR] Вебмастер отклонил фильтр QUERY по точному URL; широкий fallback не выполнялся',
                  429:'[ERROR] Лимит API Вебмастера; повтор не выполнялся'}
        raise WebmasterPageError(messages.get(response.status_code,f'[ERROR] Webmaster HTTP {response.status_code}'))
    try:
        payload=response.json()
    except ValueError:
        raise WebmasterPageError('Webmaster returned non-JSON') from None
    result=parse_response(payload,url,body)
    result['raw_response']=payload
    return result
