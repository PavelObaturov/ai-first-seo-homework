"""Official asynchronous URL/query export, base quota only. Never enables PRO."""
from datetime import date
from urllib.parse import quote,urlsplit
import requests
from dotenv import dotenv_values
from core import validate_url


def base_body(url,dates):
    validate_url(url)
    parsed=urlsplit(url)
    if parsed.query:
        raise ValueError('Parameterized URL needs a separately verified export path contract')
    if not isinstance(dates,list) or not dates or len(dates)!=len(set(dates)) or len(dates)>100:
        raise ValueError('Need1..100 distinct dates within the base daily maximum')
    for day in dates:date.fromisoformat(day)
    return dict(dates=sorted(dates),paths=[parsed.path or '/'],region_ids=[],use_pro_tariff='false')


class BaseExportClient:
    def __init__(self,config,host_id,session=None):
        values=dotenv_values(config)
        self.token=values.get('YANDEX_WEBMASTER_TOKEN')
        user=values.get('YANDEX_WEBMASTER_USER_ID')
        if not self.token or not user or not str(user).isdigit():
            raise ValueError('Missing existing Webmaster config')
        self.base=f'https://api.webmaster.yandex.net/v4/user/{user}/hosts/{quote(host_id,safe="")}/pro'
        self.host_id=host_id
        self.session=session or requests

    def call(self,method,path,body=None):
        try:
            response=self.session.request(method,self.base+path,headers={'Authorization':'OAuth '+self.token,'Accept':'application/json'},json=body,timeout=30,allow_redirects=False)
        except requests.RequestException:
            raise RuntimeError('Webmaster base export network error; no automatic retry') from None
        if response.status_code!=200:
            raise RuntimeError(f'Webmaster base export HTTP {response.status_code}; no PRO fallback')
        payload=response.json()
        if not isinstance(payload,dict):raise ValueError('Unexpected export response')
        return payload

    def limits(self):return self.call('GET','/limits')
    def dates(self):return self.call('GET','/serp/dates')

    def start(self,url,dates):
        parsed=urlsplit(url)
        expected=f'{parsed.scheme}:{parsed.hostname}:{parsed.port or (443 if parsed.scheme=="https" else 80)}'
        if expected!=self.host_id:raise ValueError('Export host does not match this exact page')
        payload=self.call('POST','/serp/queries/download/',base_body(url,dates))
        if payload.get('pro_quota_used')!=0:
            raise RuntimeError('Provider reported nonzero PRO quota despite explicit base-only request; stop')
        return payload

    def status(self,task_id):
        import uuid
        return self.call('GET','/serp/queries/download/'+str(uuid.UUID(task_id)))
