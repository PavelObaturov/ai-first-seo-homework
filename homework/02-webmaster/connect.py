"""Finish course OAuth setup using a token the user saved locally.

Only read-only GET /user and GET /user/{id}/hosts are used. No OAuth app,
site, verification, token, or other cloud resource is created here.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlparse

import requests

BASE=Path(__file__).resolve().parents[2]
ENV_PATH=BASE/'configs'/'webmaster'/'.env'
API='https://api.webmaster.yandex.net/v4'
PROJECT_DOMAINS={'vorota-vam.ru','zabory-vam.ru','naves-vam.ru','amv.com.ru'}


class SetupError(RuntimeError):
    pass


def read_config(path):
    content=Path(path).read_bytes() if Path(path).exists() else b''
    values={}
    for line in content.decode('utf-8-sig').splitlines():
        line=line.strip()
        if line and not line.startswith('#') and '=' in line:
            key,value=line.split('=',1)
            values[key.strip()]=value.strip().strip('\"').strip("'")
    return content,values


def api_json(path,token):
    try:
        response=requests.get(API+path,headers={'Authorization':'OAuth '+token},
                              timeout=20,allow_redirects=False)
    except requests.RequestException:
        raise SetupError('Не удалось связаться с API Яндекс.Вебмастера.') from None
    if response.status_code!=200:
        explanations={401:'Токен не принят.',403:'Недостаточно прав доступа.'}
        raise SetupError(f'HTTP {response.status_code}. '+explanations.get(response.status_code,'API не подтвердил запрос.'))
    try:
        payload=response.json()
    except ValueError:
        raise SetupError('API вернул не JSON.') from None
    if not isinstance(payload,dict):
        raise SetupError('Неожиданный формат ответа API.')
    return payload


def project_hosts(payload):
    hosts=payload.get('hosts')
    if not isinstance(hosts,list):
        raise SetupError('В ответе отсутствует список сайтов.')
    selected=[]
    for item in hosts:
        url=item.get('ascii_host_url') or item.get('unicode_host_url') or ''
        hostname=(urlparse(url).hostname or '').lower()
        if hostname.startswith('www.'):
            hostname=hostname[4:]
        if hostname in PROJECT_DOMAINS:
            selected.append({'domain':hostname,'url':url,'host_id':item.get('host_id'),
                             'verified':item.get('verified') is True})
    return selected


def save_user_id(path,initial,user_id):
    path=Path(path)
    if path.read_bytes()!=initial:
        raise SetupError('Файл настроек изменился во время проверки; повторите подключение.')
    lines=initial.decode('utf-8-sig').splitlines()
    new=[]
    updated=False
    for line in lines:
        if line.partition('=')[0].strip()=='YANDEX_WEBMASTER_USER_ID':
            if not updated:
                new.append('YANDEX_WEBMASTER_USER_ID='+str(user_id))
                updated=True
        else:
            new.append(line)
    if not updated:
        new.append('YANDEX_WEBMASTER_USER_ID='+str(user_id))
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as file:
            temporary=Path(file.name)
            file.write('\n'.join(new)+'\n')
        os.replace(temporary,path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def connect(path=ENV_PATH):
    initial,config=read_config(path)
    token=config.get('YANDEX_WEBMASTER_TOKEN','').strip()
    if not token or token in ('your_token','y0_...','y0_твой_токен'):
        raise SetupError('Сначала сохраните полученный токен в YANDEX_WEBMASTER_TOKEN локального .env.')
    user=api_json('/user',token).get('user_id')
    if isinstance(user,bool) or not isinstance(user,(str,int)) or not re.fullmatch(r'\d+',str(user)):
        raise SetupError('API не вернул корректный user_id.')
    hosts=project_hosts(api_json(f'/user/{user}/hosts',token))
    save_user_id(path,initial,user)
    return {'api_access_confirmed':True,'user_id_saved':True,'project_hosts':hosts,
            'project_sites_available':any(host['verified'] for host in hosts)}


def main():
    parser=argparse.ArgumentParser(description='Проверка подключения Вебмастера после сохранения токена')
    parser.add_argument('--connect',action='store_true',help='Два запроса чтения к API и сохранение user_id')
    args=parser.parse_args()
    try:
        if args.connect:
            result=connect()
        else:
            _,config=read_config(ENV_PATH)
            result={'token_present':bool(config.get('YANDEX_WEBMASTER_TOKEN')),
                    'user_id_present':bool(config.get('YANDEX_WEBMASTER_USER_ID')),
                    'network_requests':0}
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0
    except (SetupError,OSError,UnicodeError) as error:
        # Do not print config contents, raw HTTP bodies, headers or tokens.
        message=str(error) if isinstance(error,SetupError) else 'Не удалось прочитать или сохранить локальные настройки.'
        print('[ERROR] '+message)
        return 1


if __name__=='__main__':
    if sys.platform=='win32':
        for stream in (sys.stdout,sys.stderr):
            if hasattr(stream,'reconfigure'):
                stream.reconfigure(encoding='utf-8',errors='replace')
    sys.exit(main())
