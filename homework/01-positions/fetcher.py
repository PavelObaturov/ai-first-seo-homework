"""
Модуль запросов к XMLRiver API.

Архитектура: один SERP — источник и для позиции, и для конкурентов.
`fetch_serps()` тянет выдачу (список URL) один раз на ключ+ПС+гео и кэширует её.
Из готового SERP считаются позиция любого домена и ТОП-N конкурентов —
без повторных запросов. Ошибочные ответы в кэш НЕ попадают.
"""

import os
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests
from tqdm import tqdm
from dotenv import load_dotenv

from cache import serp_key, get_serp, put_serp, save_cache

load_dotenv(Path(__file__).parent / "config.env")

XMLRIVER_YANDEX_URL = "https://xmlriver.com/yandex/xml"
XMLRIVER_GOOGLE_URL = "https://xmlriver.com/search/xml"

GOOGLE_LOC_DEFAULT = os.getenv("GOOGLE_LOC", "1011969")       # Москва (Criteria ID)
GOOGLE_LR_DEFAULT = os.getenv("GOOGLE_LR", "ru")
GOOGLE_COUNTRY_DEFAULT = os.getenv("GOOGLE_COUNTRY", "2643")  # Россия (было 2036 = Австралия!)

YANDEX_RETRIES = 3
GOOGLE_RETRIES = 5          # SKILL.md обещал 5; в коде было 2
GOOGLE_PAGES = 3            # страницы 1..3 (XMLRiver нумерует с 1, не с 0)
SAVE_EVERY = 20             # периодически сбрасываем кэш, чтобы не терять прогресс


# ============================ утилиты домена ============================

def _normalize_domain(domain: str) -> str:
    """Приводит домен к единому виду (без протокола, www, пути, порта)."""
    d = domain.strip().lower()
    if d.startswith("http://"):
        d = d[7:]
    elif d.startswith("https://"):
        d = d[8:]
    d = d.split("/")[0].split("?")[0].split("#")[0]
    if ":" in d:
        d = d.split(":")[0]
    if d.startswith("www."):
        d = d[4:]
    return d


def _domain_matches(url: str, target: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        return host == target or host.endswith("." + target)
    except Exception:
        return False


CONFIG_ENV = Path(__file__).parent / "config.env"


def _keys():
    user_id = os.getenv("XMLRIVER_USER_ID")
    api_key = os.getenv("XMLRIVER_API_KEY")
    if (not user_id or not api_key
            or user_id.strip() == "your_user_id"
            or api_key.strip() == "your_api_key"):
        raise ValueError(
            f"Не заданы XMLRIVER_USER_ID и XMLRIVER_API_KEY в {CONFIG_ENV}. "
            "Скопируй config.env.example в config.env и впиши ключи XMLRiver (см. README.md). "
            "Мок-режима нет: без ключей скилл не запускается."
        )
    return user_id, api_key


def check_keys():
    """Проверка ключей на старте — до чтения кэша и запуска потоков."""
    _keys()


def _safe_api_message(value):
    text = str(value)
    for name in ("XMLRIVER_USER_ID", "XMLRIVER_API_KEY"):
        secret = os.getenv(name)
        if secret:
            text = text.replace(secret, "[скрыто]")
    return text


def _urls_from_xml(root):
    """Список URL из XML в порядке выдачи."""
    return [
        (u.text or "").strip()
        for group in root.findall(".//group")
        for u in group.findall(".//url")
        if (u.text or "").strip()
    ]


# ============================ SERP: реальные запросы ============================
# Возвращают list[str] при успехе (пустой список = валидная пустая выдача)
# и None при сбое (сеть/API) — None НЕ кэшируется.

def _fetch_serp_yandex(keyword, region):
    user_id, api_key = _keys()
    params = {"user": user_id, "key": api_key, "query": keyword, "lr": region, "groupby": 100}

    for attempt in range(YANDEX_RETRIES):
        try:
            resp = requests.get(XMLRIVER_YANDEX_URL, params=params, timeout=90)
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            err = (root.find("response") or root).find("error")
            if err is not None:
                print(f"  [WARN] XMLRiver Яндекс '{keyword}': {err.get('code','?')} {_safe_api_message((err.text or '').strip())}")
                time.sleep(2 * (attempt + 1))
                continue
            return _urls_from_xml(root)
        except requests.RequestException as e:
            print(f"  [WARN] Сеть Яндекс '{keyword}' ({attempt + 1}/{YANDEX_RETRIES}): {type(e).__name__}")
            time.sleep(2 * (attempt + 1))
        except ET.ParseError as e:
            print(f"  [WARN] XML Яндекс '{keyword}': {e}")
            return None
    return None


def _google_page(keyword, loc, country, page):
    """Одна страница Google. Возвращает (urls, ok). ok=False — фатальный сбой."""
    user_id, api_key = _keys()
    params = {
        "user": user_id, "key": api_key, "query": keyword,
        "loc": loc or GOOGLE_LOC_DEFAULT,
        "country": country or GOOGLE_COUNTRY_DEFAULT,
        "lr": GOOGLE_LR_DEFAULT,
        "page": page,
    }
    for attempt in range(GOOGLE_RETRIES):
        try:
            resp = requests.get(XMLRIVER_GOOGLE_URL, params=params, timeout=20)
            resp.raise_for_status()
            if not resp.content.strip():
                raise ET.ParseError("пустой ответ")
            root = ET.fromstring(resp.content)
            err = (root.find("response") or root).find("error")
            if err is not None:
                code = err.get("code", "?")
                if code in ("500", "111", "32", "33"):          # временные — ретраим
                    time.sleep(1.5 * (attempt + 1))
                    continue
                print(f"  [WARN] XMLRiver Google '{keyword}' (page {page}): {code} {_safe_api_message((err.text or '').strip())}")
                return [], False
            return _urls_from_xml(root), True
        except requests.RequestException as e:
            print(f"  [WARN] Сеть Google '{keyword}' page {page} ({attempt + 1}/{GOOGLE_RETRIES}): {type(e).__name__}")
            time.sleep(1.5 * (attempt + 1))
        except ET.ParseError as e:
            print(f"  [WARN] XML Google '{keyword}' (page {page}): {e}")
            return [], False
    return [], False


def _fetch_serp_google(keyword, loc, country):
    all_urls = []
    for page in range(1, GOOGLE_PAGES + 1):     # 1, 2, 3
        urls, ok = _google_page(keyword, loc, country, page)
        if not ok:
            return None
        if not urls:
            break
        all_urls.extend(urls)
        time.sleep(0.3)
    return all_urls


# ============================ Оркестрация SERP ============================

def fetch_serps(keywords, engine="yandex", region=213, google_loc=None, google_country=None,
                cache=None, max_workers=8):
    """
    Тянет SERP по каждому ключу (с кэшем). Возвращает список (keyword, urls|None)
    в исходном порядке. urls=None → запрос не удался (в кэш не попадает).
    """
    if cache is None:
        cache = {}

    geo = str(region) if engine == "yandex" \
        else f"{google_loc or GOOGLE_LOC_DEFAULT}:{google_country or GOOGLE_COUNTRY_DEFAULT}:{GOOGLE_LR_DEFAULT}:pages={GOOGLE_PAGES}"
    lock = threading.Lock()
    results = [None] * len(keywords)
    done = {"n": 0}

    def work(i, keyword):
        key = serp_key(keyword, geo, engine)
        with lock:
            cached = get_serp(cache, key)
        if cached is not None:
            return i, keyword, cached

        urls = _fetch_serp_google(keyword, google_loc, google_country) if engine == "google" \
            else _fetch_serp_yandex(keyword, region)

        if urls is not None:                    # успех (в т.ч. пустой) — кэшируем
            with lock:
                put_serp(cache, key, urls)
                done["n"] += 1
                if done["n"] % SAVE_EVERY == 0:
                    save_cache(cache)
        time.sleep(0.15)
        return i, keyword, urls

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # One job per unique query avoids simultaneous duplicate paid requests.
        unique_keywords = list(dict.fromkeys(keywords))
        futures = [executor.submit(work, i, kw) for i, kw in enumerate(unique_keywords)]
        by_keyword = {}
        for future in tqdm(as_completed(futures), total=len(futures), desc=f"SERP ({engine})"):
            i, keyword, urls = future.result()
            by_keyword[keyword] = urls

    results = [(keyword, by_keyword[keyword]) for keyword in keywords]

    return results


# ============================ Из SERP → позиции / конкуренты ============================

def positions_from_serps(serps, domain):
    """position: >0 — позиция в выдаче, 0 — не найден, -1 — запрос не удался."""
    target = _normalize_domain(domain)
    today = datetime.now().strftime("%Y-%m-%d")
    out = []
    for keyword, urls in serps:
        if urls is None:
            out.append({"keyword": keyword, "position": -1, "url": "", "date": today})
            continue
        pos, found = 0, ""
        for i, url in enumerate(urls, start=1):
            if _domain_matches(url, target):
                pos, found = i, url
                break
        out.append({"keyword": keyword, "position": pos, "url": found, "date": today})
    return out


def competitors_from_serps(serps, top_n=10):
    out = []
    for keyword, urls in serps:
        row = {"keyword": keyword}
        row["request_status"] = "error" if urls is None else "ok"
        lst = urls or []
        for i in range(1, top_n + 1):
            row[f"url_{i}"] = lst[i - 1] if i <= len(lst) else ""
        out.append(row)
    return out
