"""
Клиент Яндекс.Вебмастер API v4.

Только реальный API https://api.webmaster.yandex.net/v4, мок-режима нет.
Параметр use_real в функциях оставлен для совместимости: модуль 3
(content-history, weak-pages) вызывает их с use_real=True. Ни на что не влияет.

Эндпоинты (все под /user/{user_id}/hosts/{host_id}):
    - Запросы:    query-analytics/list        (POST) — показы, клики, CTR, позиция
    - Индексация: search-urls/in-search/samples/
    - Ссылки:     links/external/samples/
Авторизация: заголовок  Authorization: OAuth {token}

Почему query-analytics/list, а не search-queries/popular/:
    popular/ отдаёт лишь «топ-выборку» за короткое окно и легко возвращает нули,
    если не передать индикаторы. query-analytics/list даёт полный список запросов
    за период с полями IMPRESSIONS/CLICKS/CTR/POSITION по дням — их и агрегируем.
"""

import requests
import json
import hashlib

API = "https://api.webmaster.yandex.net/v4"
TIMEOUT = 30

# Лимиты API на один запрос (максимум, что отдаёт эндпоинт за раз)
PAGE_QUERIES = 500
PAGE_SAMPLES = 100
PAGE_LINKS = 100


def _headers(token):
    return {"Authorization": f"OAuth {token}"}


def _items(response, key):
    try:
        payload = response.json()
    except ValueError as error:
        raise RuntimeError('API вернул не JSON; пустой успешный отчёт не создаётся.') from error
    if not isinstance(payload, dict) or key not in payload or not isinstance(payload[key], list):
        raise RuntimeError(f'Неожиданная схема ответа API: отсутствует список {key}.')
    return payload[key]


def _check_page(items, seen):
    fingerprint = hashlib.sha256(json.dumps(items,sort_keys=True,ensure_ascii=False).encode('utf-8')).hexdigest()
    if fingerprint in seen:
        raise RuntimeError('API повторяет страницу пагинации; выгрузка остановлена вместо бесконечного цикла.')
    seen.add(fingerprint)


def _check(resp):
    """Единая обработка ошибок API."""
    if 300 <= resp.status_code < 400:
        raise RuntimeError("API вернул перенаправление; автоматический переход отключён.")
    if resp.status_code == 401:
        raise RuntimeError("401 — неверный или просроченный токен")
    if resp.status_code == 403:
        raise RuntimeError("403 — недостаточно прав токена или пользователя; проверьте оба доступа "
                           "webmaster:hostinfo и webmaster:verify, user_id и доступ к сайту.")
    if resp.status_code == 404:
        raise RuntimeError("404 — ресурс не найден (проверь host_id / user_id)")
    resp.raise_for_status()
    return resp


def _paginate(url, token, params, page_size, item_key, limit=None, metadata=None):
    """Постранично забирает элементы через offset (GET). limit=None → выгрузить всё."""
    out, offset, seen = [], 0, set()
    while limit is None or len(out) < limit:
        want = page_size if limit is None else min(page_size, limit - len(out))
        page = list(params) + [("limit", want), ("offset", offset)]
        resp = _check(requests.get(url, headers=_headers(token), params=page, timeout=TIMEOUT,
                                  allow_redirects=False))
        items = _items(resp, item_key)
        _record_page(resp, items, want, metadata)
        if not items:
            break
        _check_page(items,seen)
        out.extend(items)
        offset += len(items)
        if len(items) < want:
            break
    return out if limit is None else out[:limit]


def _record_page(response, items, requested, metadata):
    if len(items) > requested:
        raise RuntimeError('API вернул больше записей, чем запрошено; ограниченная выгрузка остановлена.')
    if metadata is not None:
        payload = response.json()
        count = payload.get('count')
        if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
            metadata['provider_available_count'] = count
        metadata['requests'] = metadata.get('requests', 0) + 1
        metadata['fetched'] = metadata.get('fetched', 0) + len(items)


def _fetch_query_analytics(host_id, token, user_id, limit=None, metadata=None):
    """Сырые посуточные данные query-analytics/list (POST, с пагинацией по offset).

    Возвращает список записей вида
        {"text_indicator": {"value": <запрос>}, "statistics": [{date, field, value}, ...]}
    где field ∈ IMPRESSIONS / CLICKS / CTR / POSITION / DEMAND.
    Одна загрузка используется и для агрегата, и для разбивки по дням.
    """
    url = f"{API}/user/{user_id}/hosts/{host_id}/query-analytics/list"
    if limit is not None and limit < 1:
        raise ValueError('Лимит запросов должен быть положительным.')
    out, offset, seen = [], 0, set()
    while limit is None or len(out) < limit:
        want = PAGE_QUERIES if limit is None else min(PAGE_QUERIES, limit - len(out))
        body = {"offset": offset, "limit": want,
                "device_type_indicator": "ALL", "text_indicator": "QUERY",
                "search_location": "WEB_LOCATION"}
        resp = _check(requests.post(url, headers=_headers(token), json=body, timeout=TIMEOUT,
                                   allow_redirects=False))
        items = _items(resp, "text_indicator_to_statistics")
        _record_page(resp, items, want, metadata)
        if not items:
            break
        _check_page(items,seen)
        out.extend(items)
        offset += len(items)
        if len(items) < want:
            break
    return out


def get_popular_queries(host_id, token, user_id=None, limit=None, use_real=True, raw=None):
    """Запросы с метриками из query-analytics/list: query_text, impressions, clicks, ctr, position.

    API отдаёт статистику по дням; здесь она агрегируется за весь доступный период:
    показы и клики суммируются, позиция — средневзвешенная по показам,
    CTR считается как clicks / impressions.
    Возвращается список, отсортированный по показам (limit — максимум строк).
    """
    # query -> {impressions, clicks, pos_weighted_sum, weight}
    agg = {}
    for it in (raw if raw is not None else _fetch_query_analytics(host_id, token, user_id)):
        q = it["text_indicator"]["value"]
        a = agg.setdefault(q, {"impressions": 0.0, "clicks": 0.0, "pw": 0.0, "w": 0.0})
        # позицию за день взвешиваем на показы того же дня
        day_impr, day_pos = {}, {}
        for s in it.get("statistics", []):
            field, value, date = s["field"], s["value"], s["date"]
            if field == "IMPRESSIONS":
                a["impressions"] += value
                day_impr[date] = value
            elif field == "CLICKS":
                a["clicks"] += value
            elif field == "POSITION":
                day_pos[date] = value
        for date, pos in day_pos.items():
            weight = day_impr.get(date, 0)
            a["pw"] += pos * weight
            a["w"] += weight

    rows = []
    for q, a in agg.items():
        impressions, clicks = a["impressions"], a["clicks"]
        position = a["pw"] / a["w"] if a["w"] else None
        rows.append({
            "query_text": q,
            "impressions": int(impressions),
            "clicks": int(clicks),
            "ctr": round(clicks / impressions * 100, 2) if impressions else 0.0,
            "position": round(position, 1) if position is not None else None,
        })
    rows.sort(key=lambda r: r["impressions"], reverse=True)
    return rows[:limit] if limit else rows


def get_query_daily(host_id, token, user_id=None, limit=None, use_real=True, raw=None):
    """Запросы по дням (длинная таблица): date, query_text, impressions, clicks, ctr, position.

    Разворачивает посуточную статистику query-analytics/list — строка на пару «запрос × день».
    Сортировка: сначала по дате, внутри дня — по показам. limit — максимум строк.
    """
    rows = []
    for it in (raw if raw is not None else _fetch_query_analytics(host_id, token, user_id)):
        q = it["text_indicator"]["value"]
        # собираем метрики по каждой дате
        by_date = {}
        for s in it.get("statistics", []):
            by_date.setdefault(s["date"], {})[s["field"]] = s["value"]
        for date, m in by_date.items():
            impressions = m.get("IMPRESSIONS", 0) or 0
            clicks = m.get("CLICKS", 0) or 0
            position = m.get("POSITION")
            rows.append({
                "date": date,
                "query_text": q,
                "impressions": int(impressions),
                "clicks": int(clicks),
                "ctr": round(clicks / impressions * 100, 2) if impressions else 0.0,
                "position": round(position, 1) if position is not None else None,
            })
    rows.sort(key=lambda r: (r["date"], -r["impressions"]))
    return rows[:limit] if limit else rows


def get_indexation_status(host_id, token, user_id=None, limit=None, use_real=True, metadata=None):
    """Страницы в поиске (индексация): url, title, last_access, status."""
    url = f"{API}/user/{user_id}/hosts/{host_id}/search-urls/in-search/samples/"
    rows = []
    for s in _paginate(url, token, [], PAGE_SAMPLES, "samples", limit, metadata):
        rows.append({
            "url": s.get("url"),
            "title": s.get("title"),
            "last_access": s.get("last_access"),
            "status": "В поиске",
        })
    return rows


def get_external_links(host_id, token, user_id=None, limit=None, use_real=True, metadata=None):
    """Внешние ссылки: source_url, target_url, discovery_date."""
    url = f"{API}/user/{user_id}/hosts/{host_id}/links/external/samples/"
    rows = []
    for l in _paginate(url, token, [], PAGE_LINKS, "links", limit, metadata):
        rows.append({
            "source_url": l.get("source_url"),
            "target_url": l.get("destination_url"),
            "discovery_date": l.get("discovery_date"),
        })
    return rows
