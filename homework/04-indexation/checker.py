"""
Проверка индексации URL через XMLRiver (site:-запрос).

Для каждого URL делается запрос `site:<url>` в поисковике. Если именно этот URL
присутствует в выдаче — страница в индексе. Работает по любому URL, включая
чужие сайты. Ошибочные ответы (сеть/API) в кэш не кладутся. Кэш — 24 часа.
"""
import os
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from tqdm import tqdm

import cache

load_dotenv(Path(__file__).parent / "config.env")

YANDEX_URL = "https://xmlriver.com/yandex/xml"
GOOGLE_URL = "https://xmlriver.com/search/xml"
RETRIES = 6                                           # XMLRiver Google флапает (код 500) — ретраим настойчивее
EMPTY_CONFIRM = 3                                      # сколько раз подтвердить «пусто», прежде чем «не в индексе»
YANDEX_LR = os.getenv("YANDEX_LR", "213")              # Москва
GOOGLE_LOC = os.getenv("GOOGLE_LOC", "1011969")        # Москва
GOOGLE_COUNTRY = os.getenv("GOOGLE_COUNTRY", "2643")   # Россия


def _keys():
    u, k = os.getenv("XMLRIVER_USER_ID"), os.getenv("XMLRIVER_API_KEY")
    if not u or not k:
        raise SystemExit("Нет XMLRIVER_USER_ID / XMLRIVER_API_KEY в config.env")
    return u, k


def _norm(url):
    """URL для сравнения: без схемы, www и хвостового слэша, в нижнем регистре."""
    p = urlparse(url if "://" in url else "https://" + url)
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = (p.path or "/").rstrip("/") or "/"
    return host + path


def _serp_urls(content):
    """(urls, err). urls: список из выдачи, [] — нет результатов (код 15), None — сбой.
    err: None | код ошибки XMLRiver (строка, напр. '500') — для показа в отчёте."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return None, "parse"
    resp = root.find("response")
    err = (resp if resp is not None else root).find("error")
    if err is not None:
        code = err.get("code") or "?"
        if code == "15":
            return [], None                              # 15 = нет результатов (валидно)
        return None, code                                # реальная ошибка (500 и пр.)
    return [(d.findtext("url") or "").strip() for d in root.findall(".//doc")], None


def _query(engine, url):
    """(urls, err). urls — список url выдачи или None при сбое; err — код ошибки XMLRiver.
    Яндекс — оператор url:"<url>" (точная проверка одной страницы; site: для главной
    возвращает весь сайт и даёт ложное «нет»). Google — site:<url>."""
    raise RuntimeError('Paid XMLRiver mode is deferred; not enabled in this working copy.')
    u, k = _keys()
    if engine == "yandex":
        endpoint = YANDEX_URL
        params = {"user": u, "key": k, "query": f'url:"{url}"',
                  "lr": YANDEX_LR, "groupby": 10}
    else:
        endpoint = GOOGLE_URL
        params = {"user": u, "key": k, "query": f"site:{url}",
                  "loc": GOOGLE_LOC, "country": GOOGLE_COUNTRY, "lr": "ru", "page": 1}
    # XMLRiver Google флапает: то 500, то ЛОЖНОЕ «нет результатов» (код 15) для
    # проиндексированной страницы. Поэтому: непустой ответ → сразу возвращаем (в индексе);
    # пустой ответ подтверждаем EMPTY_CONFIRM раз (короткая пауза) — «не в индексе»
    # только если пусто стабильно; растущий бэкофф — только на реальные ошибки.
    last_err, empties = "нет ответа", 0
    for attempt in range(1, RETRIES + 1):
        try:
            r = requests.get(endpoint, params=params, timeout=60)
            r.raise_for_status()
            urls, err = _serp_urls(r.content)
            if urls:                              # есть результаты — точно в индексе
                return urls, None
            if urls == []:                        # пусто — возможно флап, перепроверяем
                empties += 1
                if empties >= EMPTY_CONFIRM:      # стабильно пусто → не в индексе
                    return [], None
                time.sleep(0.4)
                continue
            last_err = err or last_err            # None — реальная ошибка (500 и пр.)
        except requests.RequestException:
            last_err = "сеть"
        time.sleep(1.5 * attempt)
    return ([], None) if empties else (None, last_err)


def _indexed(engine, url):
    """True/False — индексируется ли URL; при сбое XMLRiver — строка-код ошибки (напр. '500'),
    а НЕ False (ошибку нельзя путать с «не в индексе»). Кэшируется только достоверный bool.

    Корень/главная: `site:` для корня возвращает внутренние страницы, самой главной в топе
    может не быть — поэтому корень засчитываем по любому результату того же хоста."""
    key = f"{engine}::{_norm(url)}"
    hit = cache.get(key)
    if hit is not None:
        return hit
    urls, err = _query(engine, url)
    if urls is None:
        return err or "ошибка"                     # код ошибки → в отчёт, не «не в индексе»
    target = _norm(url)
    host = target.split("/", 1)[0]
    if "/" not in target.rstrip("/"):              # корень/главная
        res = any(_norm(u).split("/", 1)[0] == host for u in urls if u)
    else:
        res = any(_norm(u) == target for u in urls if u)
    cache.put(key, res)
    return res


def check_urls(urls, engines):
    """Проверяет индексацию списка URL. Возвращает [{"url", <engine>: bool|'ошибка', "date"}].
    Кэш — внутри _indexed (общий персистентный кэш, если включён в run.py)."""
    results = [None] * len(urls)
    today = datetime.now().strftime("%Y-%m-%d")

    def work(i, url):
        row = {"url": url}
        for engine in engines:
            res = _indexed(engine, url)
            row[engine] = res if isinstance(res, bool) else "ошибка"   # str-код = сбой
        row["date"] = today
        return i, row

    with ThreadPoolExecutor(max_workers=6) as ex:
        futures = [ex.submit(work, i, u) for i, u in enumerate(urls)]
        for f in tqdm(as_completed(futures), total=len(urls), desc="Проверка индексации"):
            i, row = f.result()
            results[i] = row
    return results
