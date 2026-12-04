"""
Клиент TopVisor API v2. Только реальный API, без моков. Только чтение.

Особенности API:
    - Все запросы — POST с JSON-телом, даже чтение (оператор get в URL).
    - Авторизация: заголовки  Authorization: bearer {api_key}  и  User-Id: {id}.
    - Ошибки приходят массивом errors в ТЕЛЕ ответа (HTTP при этом может быть
      200) — поэтому проверяем каждый ответ, а не только статус-код.
    - Позиция "--" означает «проверено, в ТОПе не найдено» → None.

Эндпоинты:
    - Проекты:    get/projects_2/projects     (+ show_searchers_and_regions)
    - Конкуренты: get/projects_2/competitors  (заведённые в проекте, только вкл.)
    - Ключи:      get/keywords_2/keywords     (пагинация limit/offset, + частоты)
    - Позиции:    get/positions_2/history     (date1/date2, regions_indexes,
                  competitors_ids — позиции конкурентов тем же запросом)
"""

import time
import json
from datetime import datetime, timedelta

import requests

API = "https://api.topvisor.com/v2/json"
TIMEOUT = 60

# Лимиты пагинации (максимум, что просим у API за один запрос)
PAGE_KEYWORDS = 1000
PAGE_HISTORY = 500
HISTORY_WINDOW = 30  # дней в одном запросе истории (лимит API — 31 дата за запрос)
PAUSE = 0.3          # пауза между страницами — щадим лимиты API

# Типы частотностей: 1 = W (базовая), 2 = "W" (фразовая), 3 = "!W" (точная)
VOLUME_LABELS = {1: "W", 2: '"W"', 3: '"!W"'}


def _headers(api_key, user_id):
    return {
        "Content-Type": "application/json",
        "Authorization": f"bearer {api_key}",
        "User-Id": str(user_id),
    }


class TopvisorError(RuntimeError):
    def __init__(self, message, codes=()):
        self.codes = tuple(str(code) for code in codes)
        super().__init__(message)

_ALLOWED = {'projects_2/projects', 'projects_2/competitors', 'keywords_2/groups',
            'keywords_2/keywords', 'positions_2/history'}
_TRACE = []
_BUDGET = 50
_KEYWORD_LIMIT = 20

def configure(max_requests=50, keyword_limit=20):
    global _TRACE, _BUDGET, _KEYWORD_LIMIT
    if not 1 <= max_requests <= 200 or not 1 <= keyword_limit <= 1000:
        raise TopvisorError('Invalid request/keyword limit')
    _TRACE = []; _BUDGET = max_requests; _KEYWORD_LIMIT = keyword_limit

def request_log():
    return list(_TRACE)

def _post(path, body, api_key, user_id):
    if path not in _ALLOWED:
        raise TopvisorError('Only reviewed read endpoints are allowed')
    if len(_TRACE) >= _BUDGET:
        raise TopvisorError('Request budget exhausted; no further call sent')
    record = {'path': path, 'body': body}
    _TRACE.append(record)
    try:
        resp = requests.post(f'{API}/get/{path}', headers=_headers(api_key, user_id),
                             json=body, timeout=30, allow_redirects=False)
    except requests.RequestException as error:
        record['error_type'] = type(error).__name__
        raise TopvisorError('Network request failed') from None
    record['http_status'] = resp.status_code
    if resp.status_code != 200:
        raise TopvisorError(f'TopVisor HTTP {resp.status_code}')
    try:
        data = resp.json()
    except ValueError:
        raise TopvisorError('TopVisor response is not JSON') from None
    if not isinstance(data, dict):
        raise TopvisorError('TopVisor schema is not an object')
    if data.get('errors'):
        errors = data['errors']
        codes = [str(e.get('code')) for e in errors if isinstance(e, dict)] if isinstance(errors, list) else ['unknown']
        record['error_codes'] = codes
        # Never echo an arbitrary provider error body containing a credential.
        raise TopvisorError('TopVisor API: '+', '.join('['+code+']' for code in codes), codes)
    if 'result' not in data:
        raise TopvisorError('TopVisor result field is missing')
    record['result'] = data['result']
    return data['result']


# ============================ Проекты ============================

def get_projects(api_key, user_id):
    """Проекты аккаунта, строка на пару «ПС × регион»: project_id, project,
    site, searcher, searcher_key, region_index, region_key, region_name.

    region_index — индекс региона ВНУТРИ проекта (не код региона Яндекса!),
    именно он передаётся в regions_indexes при запросе позиций.
    region_key — код региона поисковика (у Яндекса 213 = Москва), нужен
    для выгрузки частотностей.
    """
    result = _post("projects_2/projects", {
        "fields": ["id", "name", "site"],
        "show_searchers_and_regions": 1,
    }, api_key, user_id)

    rows = []
    for p in result or []:
        base = {"project_id": p.get("id"), "project": p.get("name"), "site": p.get("site")}
        searchers = p.get("searchers") or []
        if not searchers:
            rows.append({**base, "searcher": "", "searcher_key": None,
                         "region_index": None, "region_key": None, "region_name": ""})
            continue
        for s in searchers:
            regions = s.get("regions") or []
            if not regions:
                rows.append({**base, "searcher": s.get("name", ""), "searcher_key": s.get("key"),
                             "region_index": None, "region_key": None, "region_name": ""})
                continue
            for r in regions:
                rows.append({**base, "searcher": s.get("name", ""), "searcher_key": s.get("key"),
                             "region_index": r.get("index"), "region_key": r.get("key"),
                             "region_name": r.get("name") or r.get("areaName") or str(r.get("key", ""))})
    return rows


def get_competitors(project_id, api_key, user_id):
    """Конкуренты, заведённые в проекте (только включённые):
    competitor_id, site, name."""
    result = _post("projects_2/competitors", {
        "project_id": int(project_id),
        "only_enabled": 1,
    }, api_key, user_id)
    return [{"competitor_id": c.get("id"), "site": c.get("url") or c.get("site") or "",
             "name": c.get("name", "")}
            for c in result or []]


def get_groups(project_id, api_key, user_id):
    """Группы ключевых фраз проекта: {group_id: name}."""
    result = _post("keywords_2/groups", {
        "project_id": int(project_id),
        "fields": ["id", "name"],
    }, api_key, user_id)
    items = result.get("groups", []) if isinstance(result, dict) else (result or [])
    return {g.get("id"): g.get("name", "") for g in items}


# ============================ Ключи ============================

def _fields_ok(project_id, fields, api_key, user_id):
    """Пробный запрос на 1 строку: принимает ли API такой набор полей."""
    try:
        _post("keywords_2/keywords", {"project_id": int(project_id), "fields": fields,
                                      "limit": 1, "offset": 0}, api_key, user_id)
        return True
    except TopvisorError as error:
        if error.codes and set(error.codes) <= {"2002", "2003"}:
            return False
        raise


def get_keywords(project_id, api_key, user_id, limit=None, volume_qualifiers=None):
    """Ключевые фразы проекта: keyword, group_id, target_url + частотности.

    volume_qualifiers: [(searcher_name, searcher_key, region_key), ...] —
    для КАЖДОЙ связки «ПС × регион» проекта подтягиваются уже собранные
    в TopVisor частотности всех типов (W / "W" / "!W"); колонка вида
    «Yandex:50:"!W"». Сбор новых частот не запускается (только чтение).
    Формат volume-полей в документации не зафиксирован, поэтому рабочие
    варианты подбираются пробными запросами; непринятые поля пропускаются.
    """
    fields = ["id", "name", "group_id"]
    if _fields_ok(project_id, fields + ["target"], api_key, user_id):
        fields.append("target")

    vol_map = {}
    for name, sk, rk in (volume_qualifiers or []):
        if rk is None:
            continue
        sk = 0 if sk in (None, "") else int(sk)
        for order in (f"{rk}:{sk}", f"{sk}:{rk}"):
            accepted = {f"volume:{order}:{t}": f"{name}:{rk}:{label}"
                        for t, label in VOLUME_LABELS.items()
                        if _fields_ok(project_id, fields + [f"volume:{order}:{t}"],
                                      api_key, user_id)}
            if accepted:
                vol_map.update(accepted)
                break
    if volume_qualifiers and not vol_map:
        print("[WARN] Частотности через API не получены (поля volume не приняты) — "
              "лист «Ключи» будет без них")

    if limit is None or limit < 1:
        raise TopvisorError("An explicit keyword limit is required")
    out, offset, seen = [], 0, set()
    all_fields = fields + list(vol_map)
    while limit is None or len(out) < limit:
        want = PAGE_KEYWORDS if limit is None else min(PAGE_KEYWORDS, limit - len(out))
        body = {"project_id": int(project_id), "fields": all_fields,
                "limit": want, "offset": offset}
        result = _post("keywords_2/keywords", body, api_key, user_id)
        items = result.get("keywords", []) if isinstance(result, dict) else (result or [])
        if not items:
            break
        signature = json.dumps(items, sort_keys=True)
        if signature in seen or len(items) > want:
            raise TopvisorError('Repeated/oversized keyword page')
        seen.add(signature)
        for k in items:
            row = {"keyword": k.get("name", ""),
                   "group_id": k.get("group_id"),
                   "target_url": k.get("target") or ""}
            for field, col in vol_map.items():
                row[col] = k.get(field)
            out.append(row)
        offset += len(items)
        if len(items) < want:
            break
        time.sleep(PAUSE)
    return out


# ============================ Позиции ============================

def _date_windows(date1, date2, span=HISTORY_WINDOW):
    """Разбивает период на окна по span дней: API отдаёт максимум 31 дату
    за запрос, а при ежедневных съёмах год истории — это 365 дат."""
    d1 = datetime.strptime(date1, "%Y-%m-%d").date()
    d2 = datetime.strptime(date2, "%Y-%m-%d").date()
    if span < 1 or d2 < d1:
        raise TopvisorError("Invalid date interval")
    out, cur = [], d1
    while cur <= d2:
        end = min(cur + timedelta(days=span - 1), d2)
        out.append((cur.isoformat(), end.isoformat()))
        cur = end + timedelta(days=1)
    return out


def _history_window(project_id, region_index, w1, w2, api_key, user_id,
                    competitors_ids):
    """Одно окно дат истории с пагинацией по ключам."""
    out, offset, seen = [], 0, set()
    while offset < _KEYWORD_LIMIT:
        want = min(PAGE_HISTORY, _KEYWORD_LIMIT-offset)
        body = {
            "project_id": int(project_id),
            "regions_indexes": [int(region_index)],
            "date1": w1, "date2": w2,
            "fields": ["name"],
            "positions_fields": ["position", "relevant_url"],
            "limit": want, "offset": offset,
        }
        if competitors_ids:
            body["competitors_ids"] = [int(c) for c in competitors_ids]
        result = _post("positions_2/history", body, api_key, user_id)
        kws = (result or {}).get("keywords", []) if isinstance(result, dict) else (result or [])
        if not kws:
            break
        signature = json.dumps(kws, sort_keys=True)
        if signature in seen or len(kws) > want:
            raise TopvisorError('Repeated/oversized history page')
        seen.add(signature)
        for kw in kws:
            name = kw.get("name", "")
            for key, val in (kw.get("positionsData") or {}).items():
                parts = key.split(":")                     # дата:проект:регион
                date, pid = parts[0], parts[1] if len(parts) > 1 else str(project_id)
                raw = val.get("position")
                if raw in (None, ""):
                    raise TopvisorError('Missing position is unknown, not a measured --')
                pos = None if raw == "--" else int(float(raw))
                if pos is not None and pos < 1:
                    raise TopvisorError('Invalid nonpositive position')
                out.append({"date": date, "keyword": name, "position": pos,
                            "url": val.get("relevant_url", "") or "", "pid": pid})
        offset += len(kws)
        if len(kws) < want:
            break
        time.sleep(PAUSE)
    return out


def get_positions(project_id, region_index, date1, date2, api_key, user_id,
                  competitors_ids=None, keywords_count=None):
    """История позиций (длинная таблица): date, keyword, position, url, pid.

    position: число, None — «--» у API (проверено, не найдено в ТОПе).
    url — relevant_url: страница, которая ранжировалась на эту дату.
    pid — чей результат: id нашего проекта или id конкурента (если переданы
    competitors_ids, их позиции приходят тем же запросом из того же ТОПа).

    Лимит API [2003]: ключи × конкуренты × регионы × даты < 35000.
    Стартовая ширина окна дат считается из keywords_count и числа
    конкурентов; если API всё равно отвечает 2003 — окно делится пополам.
    """
    n_comp = len(competitors_ids) + 1 if competitors_ids else 1
    span = HISTORY_WINDOW
    if keywords_count:
        span = max(1, min(HISTORY_WINDOW, 33000 // (max(1, keywords_count) * n_comp)))

    windows = _date_windows(date1, date2, span)
    out = []
    while windows:
        w1, w2 = windows.pop(0)
        try:
            out.extend(_history_window(project_id, region_index, w1, w2,
                                       api_key, user_id, competitors_ids))
        except RuntimeError as e:
            if "[2003]" in str(e) or "35000" in str(e):
                d1 = datetime.strptime(w1, "%Y-%m-%d").date()
                d2 = datetime.strptime(w2, "%Y-%m-%d").date()
                if d1 == d2:
                    raise      # окно уже один день — делить некуда
                mid = d1 + (d2 - d1) // 2
                windows.insert(0, ((mid + timedelta(days=1)).isoformat(), d2.isoformat()))
                windows.insert(0, (d1.isoformat(), mid.isoformat()))
                continue
            raise
        time.sleep(PAUSE)

    out.sort(key=lambda r: r["keyword"])
    out.sort(key=lambda r: r["date"], reverse=True)
    return out


# ==================== Из истории → таблицы отчёта ====================

def _cell_text(cur, prev):
    """Текст ячейки широкой таблицы: позиция + стрелка к предыдущему съёму."""
    if cur is None:
        return "--"
    txt = str(cur)
    if prev == "нет данных":
        return txt                       # первый съём — сравнивать не с чем
    if prev is None:
        return f"{txt} ▲"                # вернулся в ТОП после «--»
    d = prev - cur
    if d > 0:
        return f"{txt} ▲{d}"
    if d < 0:
        return f"{txt} ▼{-d}"
    return txt


def positions_wide(rows):
    """Широкая таблица «как в интерфейсе TopVisor»: keyword | url | даты
    (новые слева).

    В ячейке позиция и динамика к предыдущему съёму: «5 ▲3» — вырос на 3,
    «8 ▼2» — упал на 2, «4 ▲» — вернулся в ТОП после «--»; «--» — проверено,
    не в ТОПе; пусто — съёма не было. Раскраску по ТОПам делает exporter.
    """
    dates = sorted({r["date"] for r in rows}, reverse=True)
    cells, urls = {}, {}
    for r in sorted(rows, key=lambda x: x["date"]):          # старые → новые
        cells[(r["keyword"], r["date"])] = r["position"]     # int | None
        if r["url"]:
            urls[r["keyword"]] = r["url"]                    # новее — перезапишет
    out = []
    for kw in sorted({r["keyword"] for r in rows}):
        row = {"keyword": kw, "url": urls.get(kw, "")}
        for i, d in enumerate(dates):
            if (kw, d) not in cells:
                row[d] = ""
                continue
            prev = next((cells[(kw, p)] for p in dates[i + 1:] if (kw, p) in cells),
                        "нет данных")
            row[d] = _cell_text(cells[(kw, d)], prev)
        out.append(row)
    return out


# Видимость: вклад позиции в формулу (доля ТОПа, взвешенная на частотность).
# Локальная формула — может отличаться от цифры в интерфейсе TopVisor.
VIS_FACTORS = ((3, 1.0), (10, 0.7), (30, 0.3), (100, 0.1))


def _vis_factor(pos):
    if pos is None:
        return 0.0
    for limit, k in VIS_FACTORS:
        if pos <= limit:
            return k
    return 0.0


def _visibility(pos_by_kw, weights=None):
    """Видимость, %: Σ(вес × вклад позиции) / Σ(вес). Вес = частотность W
    (нет частоты — вес 1; нет частот вообще — невзвешенная видимость)."""
    weights = weights or {}
    num = den = 0.0
    for kw, pos in pos_by_kw.items():
        w = weights.get(kw)
        w = 1 if w is None else float(w)
        if w < 0: raise TopvisorError("Negative keyword weight")
        num += w * _vis_factor(pos)
        den += w
    return round(num / den * 100, 1) if den else None


def summary_from_positions(rows, weights=None):
    """Сводка по датам: всего ключей, ТОП-3/10/100, не найдено, средняя
    позиция, видимость (weights: {keyword: частотность} — для взвешивания).

    Считается локально из уже выгруженной истории — ноль лишних запросов к API.
    """
    by_date = {}
    for r in rows:
        d = by_date.setdefault(r["date"], {"total": 0, "top1": 0, "top3": 0,
                                           "top10": 0, "top100": 0, "not_found": 0,
                                           "pos_sum": 0.0, "pos_n": 0, "pos_by_kw": {}})
        d["total"] += 1
        p = r["position"]
        d["pos_by_kw"][r["keyword"]] = p
        if p is None:
            d["not_found"] += 1
            continue
        d["pos_sum"] += p
        d["pos_n"] += 1
        if p == 1:
            d["top1"] += 1
        if p <= 3:
            d["top3"] += 1
        if p <= 10:
            d["top10"] += 1
        if p <= 100:
            d["top100"] += 1
    out = []
    for date in sorted(by_date, reverse=True):
        d = by_date[date]
        out.append({
            "date": date,
            "keywords_total": d["total"],
            "top1": d["top1"],
            "top3": d["top3"],
            "top10": d["top10"],
            "top100": d["top100"],
            "not_found": d["not_found"],
            "avg_position": round(d["pos_sum"] / d["pos_n"], 1) if d["pos_n"] else None,
            "visibility": _visibility(d["pos_by_kw"], weights),
        })
    return out
