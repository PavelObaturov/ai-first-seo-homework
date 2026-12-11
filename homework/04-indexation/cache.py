"""
Персистентный кэш результатов проверки индексации через XMLRiver.

Зачем: полный прогон сайта — это сотни-тысячи запросов к XMLRiver (платно и
медленно). Кэш переживает между прогонами: повторный запуск не бьёт по API за
теми URL, что уже проверяли, а добирает только новые / протухшие.

Ключ:      "<engine>::<нормализованный url>"  (google::site.ru/page)
Значение:  {"result": bool, "ts": ISO-время}
TTL:       CACHE_TTL_HOURS в config.env (по умолчанию 24 ч).

Потокобезопасен (analyzer читает/пишет из многих потоков). Ошибки запросов
(None) НЕ кэшируются — только достоверные True/False.
"""
import json
import os
import threading
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / "config.env")

_LOCK = threading.Lock()
_STORE = {}
_PATH = None
_TTL_H = float(os.getenv("CACHE_TTL_HOURS", "24"))     # свежесть копии: < 1 дня
_FLUSH_EVERY = int(os.getenv("CACHE_FLUSH_EVERY", "10"))  # перезапись на диск каждые N записей
_since_flush = 0


def enable(path):
    """Включает кэш и загружает его с диска. Возвращает число записей."""
    global _PATH, _STORE
    _PATH = Path(path)
    if _PATH.exists():
        try:
            _STORE = json.loads(_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            _STORE = {}
    return len(_STORE)


def set_ttl(hours):
    global _TTL_H
    _TTL_H = float(hours)


def _fresh(entry):
    try:
        age_h = (datetime.now() - datetime.fromisoformat(entry["ts"])).total_seconds() / 3600
    except (KeyError, ValueError, TypeError):
        return False
    return age_h < _TTL_H


def get(key):
    """Свежий результат из кэша или None (нет / протух / кэш выключен)."""
    if _PATH is None:
        return None
    with _LOCK:
        entry = _STORE.get(key)
    return entry["result"] if entry and _fresh(entry) else None


def put(key, result):
    """Кладёт достоверный результат (True/False). None игнорируется.
    Каждые _FLUSH_EVERY записей — атомарно сбрасывает кэш на диск (переживёт падение)."""
    if _PATH is None or result is None:
        return
    global _since_flush
    with _LOCK:
        _STORE[key] = {"result": result, "ts": datetime.now().isoformat(timespec="seconds")}
        _since_flush += 1
        do_flush = _since_flush >= _FLUSH_EVERY
        if do_flush:
            _since_flush = 0
    if do_flush:
        flush()


def flush():
    """Атомарно пишет кэш на диск (tmp + replace)."""
    if _PATH is None:
        return
    with _LOCK:
        data = json.dumps(_STORE, ensure_ascii=False, indent=0)
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _PATH.with_suffix(_PATH.suffix + ".tmp")
    tmp.write_text(data, encoding="utf-8")
    tmp.replace(_PATH)


def size():
    with _LOCK:
        return len(_STORE)
