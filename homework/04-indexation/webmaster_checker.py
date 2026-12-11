"""Google URL Inspection: read indexed version using existing credentials."""
import json
from pathlib import Path
import requests
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import AuthorizedSession
URL='https://searchconsole.googleapis.com/v1/urlInspection/index:inspect'
SCOPE='https://www.googleapis.com/auth/webmasters.readonly'

def inspect_urls(urls,property_id,config_dir,checkpoint,as_of):
    checkpoint=Path(checkpoint)
    if checkpoint.exists():
        data=json.loads(checkpoint.read_text(encoding='utf-8'))
        if data.get('property')!=property_id or data.get('as_of')!=as_of:
            raise ValueError('Inspection checkpoint property/date mismatch')
    else: data={'property':property_id,'as_of':as_of,'results':{},'requests':0}
    creds=Credentials.from_authorized_user_file(str(Path(config_dir)/'token.json'),[SCOPE])
    session=AuthorizedSession(creds); new_requests=0
    try:
        for url in urls:
            if url in data['results']: continue
            new_requests+=1; data['requests']+=1
            try:
                r=session.post(URL,json={'inspectionUrl':url,'siteUrl':property_id,
                                         'languageCode':'ru-RU'},
                               timeout=(10,25),allow_redirects=False)
                item={'http_status':r.status_code}
                if r.status_code==200:
                    payload=r.json()
                    if not isinstance(payload.get('inspectionResult',{}).get('indexStatusResult'),dict):
                        raise ValueError('Unexpected inspection result')
                    item['response']=payload
                else: item['error']='API refused inspection; raw error not logged'
            except (requests.RequestException,ValueError):
                item={'http_status':None,'error':'Inspection unavailable or invalid response'}
            data['results'][url]=item
            checkpoint.parent.mkdir(parents=True,exist_ok=True)
            tmp=checkpoint.with_suffix('.tmp')
            tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            tmp.replace(checkpoint)
            print(f"Google URL Inspection: {len(data['results'])}/{len(urls)}",flush=True)
            if item['http_status'] in (401,403,429): break
    finally: session.close()
    return data['results'],{'property':property_id,'as_of':as_of,'requests_this_run':new_requests,
                             'checkpoint':str(checkpoint),'meaning':'Indexed version, not a live URL test'}
