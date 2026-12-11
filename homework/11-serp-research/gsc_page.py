"""Bounded exact-page Search Console read, with the existing readonly connection."""
from datetime import date

from core import validate_url
from gsc_client import authenticate, _query, _metric, GSCError


def page_request(url,start,end,limit=1000):
    validate_url(url)
    first,last=date.fromisoformat(start),date.fromisoformat(end)
    if first>last or type(limit) is not int or not 1<=limit<=25000:
        raise ValueError('Invalid inclusive date range or row limit1..25000')
    return dict(startDate=start,endDate=end,dimensions=['query'],rowLimit=limit,startRow=0,
                type='web',dataState='final',aggregationType='auto',
                dimensionFilterGroups=[{'groupType':'and','filters':[
                    {'dimension':'page','operator':'equals','expression':url}]}])


def fetch_page_queries(service,site,url,start,end,limit=1000):
    body=page_request(url,start,end,limit)
    payload=_query(service,site,body)  # exactly one Search Analytics request, no automatic retries
    raw=payload.get('rows',[])
    if not isinstance(raw,list) or len(raw)>limit:
        raise GSCError('Некорректная ограниченная выборка запросов GSC.')
    rows,seen=[],set()
    for row in raw:
        keys=row.get('keys',[])
        if not isinstance(keys,list) or len(keys)!=1 or not isinstance(keys[0],str) or not keys[0].strip() or keys[0] in seen:
            raise GSCError('Некорректный или повторяющийся запрос GSC.')
        seen.add(keys[0])
        rows.append(dict(query=keys[0],page=url,**{key:_metric(row,key) for key in ('impressions','clicks','position','ctr')}))
    return dict(source='gsc',state='ok' if rows else 'empty',rows=rows,
                provenance=dict(property=site,start_date=start,end_date=end,timezone='PT',
                                exact_page=url,filter='Search Analytics page equals, case-sensitive',
                                request_body=body,searchanalytics_requests=1,row_limit=limit,
                                limit_reached=len(raw)==limit,
                                response_aggregation_type=payload.get('responseAggregationType'),
                                limited_site_report_not_full_page_core=False,
                                api_does_not_guarantee_all_queries=True,
                                documentation='https://developers.google.com/webmaster-tools/v1/searchanalytics/query'))


def collect_gsc(config,site,url,start,end,limit=1000):
    # Validate before touching credentials or network. No authorization UI is opened.
    page_request(url,start,end,limit)
    return fetch_page_queries(authenticate(config),site,url,start,end,limit)
