# -*- coding: utf-8 -*-
"""Клиент Yandex Search API — Wordstat.

Сервис живёт в AI Studio (бывшая консоль Yandex Cloud):
    https://aistudio.yandex.ru/platform/folders/<folder_id>/search-api

Четыре метода, все POST на https://searchapi.api.cloud.yandex.net/v2/wordstat:
    topRequests    — похожие запросы + ассоциации (правая колонка)
    dynamics       — динамика показов по времени
    regions        — распределение по регионам
    getRegionsTree — справочник регионов

Три неочевидности, на которых легко споткнуться:
  * folderId передаётся В ТЕЛЕ запроса, не в заголовке и не в URL;
  * поле региона называется regions, а НЕ regionIds. Неверное имя API
    не отвергает — молча игнорирует и считает по всей России: «пластиковые
    окна» в Уфе дают 153 против 23663 «по стране»;
  * список фраз лежит в ключе results, не в topRequests;
  * поле count в ответе приходит СТРОКОЙ, не числом;
  * квота — 100 запросов в час НА КАТАЛОГ (не на ключ), при превышении 429.

numPhrases — до 2000 за запрос, и цена от него не зависит: тарифицируется
запрос. Занижать нет смысла.
"""
from __future__ import annotations

import json
import calendar
from datetime import date, timedelta
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SKILL_DIR))
import paths  # noqa: E402

BASE = "https://searchapi.api.cloud.yandex.net/v2/wordstat"
MAX_PHRASES = 2000
QUOTA_PER_HOUR = 100          # search-api.wordstatRequestsPerHour


class QuotaExceeded(RuntimeError):
    """Исчерпаны 100 запросов в час. Ждать или идти через Word-Keeper."""


def _to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


_NETWORK_ALLOWED = False
_BUDGET = 0
_TRACE = []


def configure_network(enabled=False, budget=0):
    global _NETWORK_ALLOWED, _BUDGET, _TRACE
    if not 0 <= budget <= 100: raise RuntimeError('Request budget must be 0..100')
    _NETWORK_ALLOWED=bool(enabled);_BUDGET=budget;_TRACE=[]


def request_log():
    return list(_TRACE)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def call(method: str, body: dict, retries: int = 1) -> dict:
    if method not in {'topRequests','dynamics','regions','getRegionsTree'}:
        raise RuntimeError('Only reviewed Wordstat methods are allowed')
    if 'regionIds' in body: raise RuntimeError('Use regions, not regionIds')
    if not _NETWORK_ALLOWED: raise RuntimeError('Network disabled; local plan only. Explicit --execute required.')
    if retries != 1: raise RuntimeError('Automatic retries disabled to prevent unbudgeted paid calls')
    if len(_TRACE)>=_BUDGET: raise RuntimeError('Request budget exhausted before network')
    key,folder=paths.key_folder()
    body={**body,'folderId':folder}
    record={'method':method,'body':body};_TRACE.append(record)
    req=urllib.request.Request(f'{BASE}/{method}',data=json.dumps(body).encode('utf-8'),
        headers={'Authorization':f'Api-Key {key}','Content-Type':'application/json'},method='POST')
    try:
        opener=urllib.request.build_opener(NoRedirect())
        with opener.open(req,timeout=30) as response:
            raw=response.read(8*1024*1024+1)
            if len(raw)>8*1024*1024: raise RuntimeError('Wordstat response exceeds local size bound')
            result=json.loads(raw)
            if not isinstance(result,dict): raise RuntimeError('Unexpected Wordstat response schema')
            record['response']=result
            return result
    except urllib.error.HTTPError as error:
        record['http_status']=error.code
        if error.code==429: raise QuotaExceeded('Wordstat returned HTTP429; no automatic repeat sent') from None
        raise RuntimeError(f'Wordstat {method}: HTTP {error.code}') from None
    except (urllib.error.URLError,ValueError) as error:
        record['error_type']=type(error).__name__
        raise RuntimeError('Wordstat transport/JSON failure; no automatic repeat sent') from None


# ---------- операторы частотности ----------
# Проверено боем на «пластиковые окна», Уфа:
#   W          15588   широкая: все словоформы и любые добавки
#   "W"          193   фразовая: только эти слова, любой порядок
#   "!W"         144   точная: словоформы зафиксированы
#   [!W]        6701   порядок зафиксирован, добавки разрешены
#   "[!W]"       101   и порядок, и словоформы
# Синтаксис ["…"] (скобки снаружи кавычек) -> HTTP 400 Invalid query.

def q_base(phrase: str) -> str:
    """W — широкая частота."""
    return " ".join(str(phrase).split())


def q_phrase(phrase: str) -> str:
    '''"W" — фразовая.'''
    return f'"{q_base(phrase)}"'


def q_exact(phrase: str, fixed_order: bool = False) -> str:
    '''"!W" — точная; fixed_order=True -> "[!W]" (порядок слов зафиксирован).'''
    if any(c in str(phrase) for c in '!"[]|()+'):
        raise RuntimeError('Exact-frequency input must be plain words, without existing operators')
    words = [w for w in q_base(phrase).split() if w]
    if not words:
        return ""
    inner = " ".join("!" + w for w in words)
    return f'"[{inner}]"' if fixed_order else f'"{inner}"'


# ---------- методы ----------

def top_request_body(phrase,region_id=None,num=MAX_PHRASES,minus=''):
    if not 1<=int(num)<=MAX_PHRASES: raise RuntimeError('numPhrases must be 1..2000')
    query=(phrase+' '+minus).strip() if minus else phrase
    if not query or len(query)>400: raise RuntimeError('Phrase must contain 1..400 characters')
    body={'phrase':query,'numPhrases':int(num)}
    if region_id is not None:
        if not str(region_id).isdigit(): raise RuntimeError('Region ID must be numeric')
        body['regions']=[str(region_id)]
    return body


def top_requests(phrase: str, region_id: str | None = None,
                 num: int = MAX_PHRASES, minus: str = "") -> dict:
    """Похожие запросы и ассоциации по фразе.

    Возвращает {total, results: [{phrase, count}], associations: [...]}.
    minus — строка «-слово -слово», добавляется к запросу: мусор не
    собирается и не занимает слоты выдачи.
    """
    body=top_request_body(phrase,region_id,num,minus)
    r = call("topRequests", body)
    if 'totalCount' not in r or _to_int(r.get('totalCount')) is None:
        raise RuntimeError('topRequests totalCount missing or invalid; not a zero-frequency observation')
    def rows(key):
        return [{"phrase": x.get("phrase", ""), "count": _to_int(x.get("count"))}
                for x in (r.get(key) or [])]
    return {"total": _to_int(r.get("totalCount")),
            "results": rows("results"),
            "associations": rows("associations")}


def frequency(phrase: str, region_id: str | None = None,
              kind: str = "exact", fixed_order: bool = False) -> int | None:
    """Частота одной фразы. kind: base | phrase | exact."""
    q = {"base": q_base, "phrase": q_phrase}.get(kind)
    q = q(phrase) if q else q_exact(phrase, fixed_order)
    if not q:
        return None
    return top_requests(q, region_id, num=1).get("total")


PERIODS = {"daily": "PERIOD_DAILY", "weekly": "PERIOD_WEEKLY",
           "monthly": "PERIOD_MONTHLY"}


def dynamics_body(phrase,region_id=None,period='monthly',months=12,as_of=None):
    if not 1<=months<=24: raise RuntimeError('months must be 1..24')
    per=PERIODS.get(period)
    if per is None: raise RuntimeError('Unsupported aggregation period')
    today=date.fromisoformat(as_of) if as_of else date.today()
    if per=='PERIOD_MONTHLY':
        end=today.replace(day=1)-timedelta(days=1)
        index=end.year*12+end.month-1-(months-1)
        start=date(index//12,index%12+1,1)
    elif per=='PERIOD_WEEKLY':
        end=today-timedelta(days=today.weekday()+1)
        start=end-timedelta(weeks=4*months-1,days=6)
    else:
        end=today-timedelta(days=1);start=end-timedelta(days=30*months-1)
    body={'phrase':phrase,'period':per,'fromDate':start.isoformat()+'T00:00:00Z',
          'toDate':end.isoformat()+'T00:00:00Z'}
    if region_id is not None:
        if not str(region_id).isdigit():raise RuntimeError('Region ID must be numeric')
        body['regions']=[str(region_id)]
    return body


def dynamics(phrase,region_id=None,period='monthly',months=12,as_of=None):
    body=dynamics_body(phrase,region_id,period,months,as_of)
    r = call("dynamics", body)
    rows = r.get("results") or r.get("dynamics") or r.get("points") or []
    return [{"period": x.get("period") or x.get("date") or x.get("fromDate"),
             "count": _to_int(x.get("count"))} for x in rows]


def regions(phrase: str, with_names: bool = True) -> list[dict]:
    """Распределение показов по регионам: [{region_id, name, count, share, affinity}].

    API отдаёт только id региона — названия подтягиваем из справочника
    (один дополнительный запрос квоты, отключается with_names=False).
    Сортировка по убыванию показов.
    """
    r = call("regions", {"phrase": phrase})
    names = region_names() if with_names else {}
    out = []
    for x in (r.get("results") or []):
        rid = str(x.get("region") or x.get("regionId") or "")
        out.append({"region_id": rid,
                    "name": names.get(rid, ""),
                    "count": _to_int(x.get("count")),
                    "share": x.get("share"),
                    "affinity": x.get("affinityIndex") if x.get("affinityIndex") is not None else x.get("affinity")})
    out.sort(key=lambda z: -(z["count"] or 0))
    return out


_NAMES_CACHE: dict[str, str] = {}


def region_names() -> dict[str, str]:
    """{id: название} из справочника регионов. Кэшируется в памяти процесса."""
    global _NAMES_CACHE
    if _NAMES_CACHE:
        return _NAMES_CACHE
    out = {r["id"]: r["name"] for r in regions_flat()}
    _NAMES_CACHE = out
    return out


def regions_tree() -> list[dict]:
    """Справочник регионов Wordstat, дерево. Узел: {id, label, children}."""
    r = call("getRegionsTree", {})
    return r.get("regions") or r.get("regionsTree") or []


def regions_flat() -> list[dict]:
    """Плоский справочник: [{id, name, level}] — обход дерева в глубину."""
    out = []

    def walk(nodes, level=0):
        for n in nodes or []:
            rid = str(n.get("id") or n.get("regionId") or "")
            if rid:
                out.append({"id": rid,
                            "name": n.get("label") or n.get("name") or "",
                            "level": level})
            walk(n.get("children"), level + 1)

    walk(regions_tree())
    return out
