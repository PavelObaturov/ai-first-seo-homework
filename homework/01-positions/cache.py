"""
Кэширование ПОИСКОВОЙ ВЫДАЧИ (SERP) в JSON.

Кэшируем сам список URL, а НЕ вычисленную позицию. Тогда из одного SERP
считаются и позиция любого домена, и конкуренты — кэш переиспользуется.
Ключ не содержит домен. TTL: 24 часа (rolling, с точностью до секунды).
Ошибочные ответы (сетевые/API) в кэш НЕ кладутся — этим занимается fetcher.
"""

import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

CACHE_FILE = Path(__file__).resolve().parent / "data" / "cache.json"
CACHE_TTL = timedelta(hours=24)
_TS_FMT = "%Y-%m-%dT%H:%M:%S"


def load_cache():
    """Загружает кэш из файла."""
    if not os.path.exists(CACHE_FILE):
        return {}
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return {}


def save_cache(cache):
    """Сохраняет кэш в файл."""
    path = Path(CACHE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as f:
            temporary = Path(f.name)
            json.dump(cache, f, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def serp_key(keyword, geo, engine):
    """Ключ SERP-кэша. geo: Яндекс — region; Google — 'loc:country'."""
    return f"serp_{keyword}_{geo}_{engine}"


def is_cache_valid(entry):
    """Проверяет TTL записи (rolling 24 часа)."""
    ts = entry.get("ts")
    if not ts:
        return False
    try:
        age = datetime.now() - datetime.strptime(ts, _TS_FMT)
        return timedelta(0) <= age < CACHE_TTL
    except (ValueError, TypeError):
        return False


def get_serp(cache, key):
    """Возвращает закэшированный список URL или None."""
    entry = cache.get(key)
    if entry and is_cache_valid(entry):
        return entry.get("urls")
    return None


def put_serp(cache, key, urls):
    """Кладёт SERP в кэш (вызывать только для успешных ответов)."""
    cache[key] = {"urls": urls, "ts": datetime.now().strftime(_TS_FMT)}
