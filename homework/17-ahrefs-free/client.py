# -*- coding: utf-8 -*-
"""Клиент бесплатных public-эндпоинтов Ahrefs APIv3.

Бесплатно и без расхода юнитов (заголовки ответа подтверждают:
x-api-units-cost-total: 0), но с 10.08.2026 нужен APIv3-ключ — примеры из
интернета без Authorization теперь отвечают 401.

    POST /v3/public/domain-rating-free        DR пачкой, до 1000 за раз
    GET  /v3/public/domain-rating-free        DR одного домена
    GET  /v3/public/domain-rating-top-domains топ-1М доменов по DR

ПОЧЕМУ POST, А НЕ GET. GET спрашивает по одному домену за запрос, и при
лимите 60 запросов в минуту тысяча доноров занимает семнадцать минут.
POST берёт тысячу целей за один запрос — те же данные приходят за
секунду. GET оставлен для одиночных проверок и как запасной путь.

Ключ берётся из configs/ahrefs/.env. Без ключа скилл падает сразу и с
объяснением: молча вернуть None значит получить отчёт, где у всех
доноров DR пустой, и списать это на «Ahrefs их не знает».
"""
from __future__ import annotations

import json
import math
import ipaddress
from pathlib import Path
from datetime import datetime,timezone
import tempfile
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from paths import ENV_FILE, load_env

BASE = "https://api.ahrefs.com/v3/public"

# Лимит APIv3 — 60 запросов в минуту на аккаунт, дальше HTTP 429.
# Секунда с копейками вместо ровной: запросы уходят не мгновенно, и при
# ровно 1.0 окно иногда закрывается на 61-м запросе.
THROTTLE_SEC = 1.05
MAX_RETRIES = 4
TIMEOUT_SEC = 60

# Потолок POST-батча из документации. Проверено: 13 целей — 0.14 с.
BATCH_SIZE = 1000

ATTRIBUTION = "Domain Rating by Ahrefs (https://ahrefs.com/)"

# Границы эндпоинта топ-доменов. Список ровно миллион строк длиной, `to`
# сверх этого отвечает 400. Хвост списка — DR 45 (проверено 11.09.2026):
# всё, что слабее, туда просто не попадает, и отсутствие домена в таблице
# означает «DR меньше 45», а не «домен неизвестен».
TOP_MAX_RANK = 1_000_000
TOP_PAGE_SIZE = 250_000
TOP_FLOOR_DR = 45


class AhrefsError(RuntimeError):
    pass


def get_token() -> str:
    load_env()
    token = (os.environ.get("AHREFS_API_TOKEN") or "").strip()
    if not token:
        raise AhrefsError(
            "нет AHREFS_API_TOKEN.\n"
            f"  Заполни {ENV_FILE}\n"
            "  Ключ бесплатный: app.ahrefs.com -> Account settings -> API keys"
        )
    return token


DR_VERSION = 'dr3'


def normalize_target(raw: str) -> str:
    text=str(raw).strip()
    try:
        parsed=urllib.parse.urlsplit(text if '://' in text else '//'+text)
        if parsed.scheme and parsed.scheme not in ('http','https'):return ''
        if parsed.username or parsed.password:return ''
        host=(parsed.hostname or '').rstrip('.').lower()
        if host.startswith('www.'):host=host[4:]
        host=host.encode('idna').decode('ascii')
        if len(host)>253 or '.' not in host:return ''
        try:ipaddress.ip_address(host);return ''
        except ValueError:pass
        if any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',label) for label in host.split('.')):return ''
        return host
    except (ValueError,UnicodeError):return ''


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return None


def validate_dr(value):
    number=float(value)
    if not math.isfinite(number) or not 0<=number<=100:raise AhrefsError('Invalid DR value')
    return number


class AhrefsClient:
    def __init__(self, token: str | None = None, log=print, network_allowed=False, request_budget=2, checkpoint_path=None):
        self.token = token
        self.network_allowed=bool(network_allowed)
        if not 1<=request_budget<=20:raise AhrefsError('Request budget must be 1..20')
        self.request_budget=request_budget;self.requests=[]
        self.checkpoint_path=Path(checkpoint_path) if checkpoint_path else None
        if self.checkpoint_path and self.checkpoint_path.exists():raise AhrefsError('Request checkpoint already exists')
        self.log = log
        self._last_call = 0.0

    # --- транспорт -------------------------------------------------

    def _wait(self) -> None:
        gap = time.monotonic() - self._last_call
        if gap < THROTTLE_SEC:
            time.sleep(THROTTLE_SEC - gap)

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.token or get_token()}",
            "Accept": "application/json",
        }

    def _call(self,req):
        if not self.network_allowed:raise AhrefsError('Network disabled; explicit --execute required')
        if len(self.requests)>=self.request_budget:raise AhrefsError('Request budget exhausted')
        self._wait();record={'method':req.get_method(),'url':req.full_url,'checked_at':datetime.now(timezone.utc).isoformat()};self.requests.append(record)
        try:
            with urllib.request.build_opener(NoRedirect()).open(req,timeout=30) as response:
                raw=response.read(64*1024*1024+1)
                if len(raw)>64*1024*1024:raise AhrefsError('Response size limit exceeded')
                data=json.loads(raw)
                if not isinstance(data,dict):raise AhrefsError('Unexpected Ahrefs response schema')
                record['http_status']=response.status
                record['api_units_cost']=response.headers.get('x-api-units-cost-total')
                record['response_sha256']=__import__('hashlib').sha256(raw).hexdigest()
                if 'domain-rating-top-domains' not in req.full_url:record['response']=data
                return data
        except urllib.error.HTTPError as error:
            record['http_status']=error.code
            error.close()
            raise AhrefsError(f'Ahrefs HTTP {error.code}; no automatic retry sent') from None
        except (urllib.error.URLError,ValueError) as error:
            record['error_type']=type(error).__name__
            raise AhrefsError('Ahrefs transport/JSON failure; no automatic retry sent') from None
        finally:
            self._last_call=time.monotonic()
            if self.checkpoint_path:
                self.checkpoint_path.parent.mkdir(parents=True,exist_ok=True)
                with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=self.checkpoint_path.parent,delete=False) as stream:
                    temporary=Path(stream.name)
                    json.dump({'version':DR_VERSION,'requests':self.requests},stream,ensure_ascii=False,indent=2)
                os.replace(temporary,self.checkpoint_path)

    def _get(self, path: str, params: dict) -> dict:
        if path not in {'domain-rating-free','domain-rating-top-domains','crawler-ips','crawler-ip-ranges'}:
            raise AhrefsError('Only reviewed public endpoints allowed')
        if not self.network_allowed:raise AhrefsError('Network disabled; explicit --execute required')
        if path.startswith('domain-rating'):params={**params,'version':DR_VERSION}
        url = f"{BASE}/{path}?{urllib.parse.urlencode(params)}"
        return self._call(urllib.request.Request(url, headers=self._headers()))

    def _post(self, path: str, payload: dict) -> dict:
        if path!='domain-rating-free':raise AhrefsError('Only the public DR batch endpoint is allowed')
        if not self.network_allowed:raise AhrefsError('Network disabled; explicit --execute required')
        payload={**payload,'version':DR_VERSION}
        headers = self._headers()
        headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            f"{BASE}/{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        return self._call(req)

    # --- эндпоинты -------------------------------------------------

    def domain_rating(self, target: str) -> float:
        """DR одной цели. Для списков брать domain_ratings — он в разы
        быстрее и тратит один запрос вместо N."""
        target=normalize_target(target)
        if not target:raise AhrefsError('Invalid target')
        data = self._get("domain-rating-free", {"target": target})
        return validate_dr(data["domain_rating"]["domain_rating"])

    def domain_ratings(self, targets: list[str]) -> dict[str, float]:
        """DR пачкой: {цель: DR}. Режет список по BATCH_SIZE сам.

        DR = 0.0 приходит и на реальный сайт без ссылок, и на домен,
        которого Ahrefs не знает вовсе (проверено на выдуманном имени).
        Различить их API не даёт, поэтому ноль отдаём как есть и не
        подменяем на None — иначе живые слабые площадки исчезнут из
        отчёта вместе с опечатками.
        """
        targets=list(dict.fromkeys(normalize_target(t) for t in targets))
        if any(not target for target in targets):raise AhrefsError('Invalid target')
        out: dict[str, float] = {}
        for i in range(0, len(targets), BATCH_SIZE):
            chunk = targets[i:i + BATCH_SIZE]
            data = self._post("domain-rating-free", {"targets": chunk})
            rows = data.get('domain_rating',{}).get('targets')
            if not isinstance(rows,list):raise AhrefsError('Batch targets field missing; not a zero DR result')
            for row in rows:
                # Ahrefs возвращает цель со слэшем на конце
                # ("gippokrat-m.ru/"), даже если спрашивали без него —
                # без нормализации ответ не сматчится с запросом.
                key = normalize_target(row.get("target", ""))
                dr = row.get("domain_rating")
                if key and dr is not None:
                    number=validate_dr(dr)
                    if key not in chunk:raise AhrefsError('Response contains an unrequested target')
                    if key in out and out[key]!=number:raise AhrefsError('Conflicting duplicate DR result')
                    out[key]=number
        return out

    def top_domains(self, start: int, end: int) -> list[dict]:
        """Кусок топ-1М по рангу. Ahrefs отдаёт максимум 250 000 строк за
        раз, а `to` больше TOP_MAX_RANK отвечает 400 — не пустым списком,
        поэтому проверяем до запроса."""
        start = max(1, int(start))
        end = min(int(end), TOP_MAX_RANK)
        if end < start:
            return []
        if end - start + 1 > TOP_PAGE_SIZE:
            raise AhrefsError(
                f"за раз не больше {TOP_PAGE_SIZE} строк, запрошено {end - start + 1}"
            )
        data = self._get("domain-rating-top-domains", {"from": start, "to": end})
        if not isinstance(data.get('domains'),list):raise AhrefsError('Top domains field is missing')
        return data['domains']


def die(msg: str) -> None:
    print(f"ОШИБКА: {msg}", file=sys.stderr)
    sys.exit(1)
