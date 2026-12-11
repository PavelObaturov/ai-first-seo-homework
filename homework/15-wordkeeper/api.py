# -*- coding: utf-8 -*-
"""Word-Keeper API: массовый съём частотностей Wordstat с операторами.

Публичное API сервиса покрывает ровно один инструмент — «Проверка частотности
с произвольными операторами». Методы (все POST, JSON-тело):
    /api/create_freqDiff  {token, text, geo, name}  -> {id}
    /api/get_result       {token, id}               -> status queue|work|ok
    /api/remove           {token, id}               -> удалить (лимит 15-40 проектов)
    /api/all_cores        {token}                   -> {cores: {id: name}}
    /api/balance          ?token=...  (GET)         -> лимиты и рубли

Проверено на практике:
  * держит ВСЕ операторы Wordstat: W, "W", "!W", [!W], "[!W]", +слово;
  * 1 лимит = 1 фраза, батч до 1000 фраз за задачу;
  * при частых запросах nginx отдаёт 429 HTML-страницей (не JSON) — ретраим;
  * при кривых операторах в ответе приходит error, пакет исключается,
    лимиты за него возвращаются на баланс.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402

BASE = "https://word-keeper.ru/api/"
BATCH = 1000
POLL_SEC = 8          # док: опрашивать раз в 5-15 сек
POLL_LIMIT = 240
MAX_PROJECTS = 15     # лимит активных проектов в аккаунте


class WordKeeperError(RuntimeError):
    pass


def _post(path: str, payload: dict, retries: int = 5) -> dict:
    last = ""
    for attempt in range(1, retries + 1):
        try:
            r = requests.post(BASE + path, json={**payload, "token": paths.token()}, timeout=90)
        except requests.RequestException as e:      # таймаут/обрыв сети — не роняем прогон
            last = f"сеть недоступна ({type(e).__name__}), попытка {attempt}"
            time.sleep(10 * attempt)
            continue
        if r.status_code == 429 or "Too Many Requests" in r.text[:200]:
            time.sleep(10 * attempt)
            last = f"429 rate limit (попытка {attempt})"
            continue
        try:
            data = r.json()
            if not isinstance(data, dict):
                raise ValueError("JSON root must be an object")
            return data
        except ValueError:
            # Не печатаем тело: прокси и диагностические страницы иногда
            # отражают URL, cookie или служебные параметры.
            content_type = r.headers.get("content-type", "unknown").split(";", 1)[0]
            last = f"HTTP {r.status_code}, не-JSON ({content_type})"
            time.sleep(5 * attempt)
    raise WordKeeperError(f"{path}: {last}")


def balance() -> dict:
    """Лимиты и рубли на счету."""
    try:
        r = requests.get(BASE + "balance", params={"token": paths.token()}, timeout=30)
    except requests.RequestException as exc:
        raise WordKeeperError(f"balance: сеть недоступна ({type(exc).__name__})") from None
    if r.status_code != 200:
        raise WordKeeperError(f"balance: HTTP {r.status_code}")
    try:
        payload = r.json()
    except ValueError:
        raise WordKeeperError("balance: ответ не JSON") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("balance"), dict):
        raise WordKeeperError("balance: неожиданная схема ответа")
    data = payload["balance"]
    return {"limit": data.get("limit"), "rub": data.get("rub")}


def all_cores() -> dict:
    """Все проекты аккаунта {id: название}."""
    return _post("all_cores", {}).get("cores", {})


def remove(project_id) -> dict:
    return _post("remove", {"id": project_id})


# ---------- операторы частот ----------

def sanitize(phrase: str) -> str:
    """Чистит фразу от символов, которые Wordstat трактует как операторы.

    Иначе сервис отвечает ошибкой на весь пакет: «Неправильное использование
    квадратных скобок» (символы [ ] в тексте — например, запрос, набранный в
    английской раскладке) или «Минус-слова не могут использоваться вместе с
    кавычками» (слово с ведущим дефисом внутри фразы).
    """
    import re
    p = re.sub(r'[\[\]"!+]', " ", str(phrase))
    p = re.sub(r"(^|\s)-+", " ", p)
    return " ".join(p.split())


def q_base(phrase: str) -> str:
    """W — базовая (широкая) частота."""
    return sanitize(phrase)


def q_phrase(phrase: str) -> str:
    '''"W" — фразовая: только эти слова, любые формы и порядок.'''
    return f'"{sanitize(phrase)}"'


def q_exact(phrase: str, fixed_order: bool = False) -> str:
    '''"!W" — точная частота (кавычки + ! у каждого слова).
    fixed_order=True → "[!W]": ещё и порядок слов зафиксирован.'''
    words = [w for w in sanitize(phrase).split() if w]
    if not words:
        return ""
    inner = " ".join("!" + w for w in words)
    if fixed_order:
        inner = "[" + inner + "]"
    return '"' + inner + '"'


# ---------- съём частот ----------

def _run_batch(queries: list[str], geo, name: str, log) -> dict[str, int | None]:
    """Одна задача: создать → дождаться → забрать → удалить."""
    created = _post("create_freqDiff", {"text": "\n".join(queries), "geo": geo, "name": name})
    if created.get("status") == "error" or not created.get("id"):
        raise WordKeeperError(f"create_freqDiff: {created.get('msg') or created}")
    pid = created["id"]
    log(f"  задача {pid}: {len(queries)} фраз, списано лимитов {created.get('limit_cost')}, "
        f"остаток {created.get('limit_balance')}")
    time.sleep(2)
    try:
        for _ in range(POLL_LIMIT):
            res = _post("get_result", {"id": pid})
            st = str(res.get("status", "")).lower()
            if st == "ok":
                if res.get("error"):
                    log(f"  ! {res['error']}")
                out = {}
                for q, v in (res.get("results") or {}).items():
                    try:
                        out[q] = int(str(v).replace(" ", ""))
                    except (TypeError, ValueError):
                        out[q] = None
                return out
            if st not in ("queue", "work"):
                raise WordKeeperError(f"get_result: {res}")
            time.sleep(POLL_SEC)
        raise WordKeeperError(f"задача {pid} не завершилась за "
                              f"{POLL_LIMIT * POLL_SEC // 60} мин")
    finally:
        try:
            remove(pid)
        except Exception:
            pass


def frequencies(phrases: list[str], geo, kind: str = "exact",
                fixed_order: bool = False, log=print) -> dict[str, int | None]:
    """Частоты по списку фраз. kind: exact ("!W") | phrase ("W") | base (W).

    Возвращает {исходная фраза: частота}. Батчами по 1000."""
    wrap = {"exact": lambda p: q_exact(p, fixed_order),
            "phrase": q_phrase, "base": q_base}.get(kind)
    if wrap is None:
        raise WordKeeperError(f"неизвестный тип частоты '{kind}' (exact|phrase|base)")

    uniq = [p for p in dict.fromkeys(phrases) if p and str(p).strip()]
    out: dict[str, int | None] = {}
    log(f"Word-Keeper: частота «{kind}» по {len(uniq)} фразам, гео {geo}, "
        f"батчами по {BATCH}")
    for i in range(0, len(uniq), BATCH):
        chunk = uniq[i:i + BATCH]
        qmap = {}
        for p in chunk:
            q = wrap(p)
            if q:
                qmap[q] = p
        res = _run_batch(list(qmap), geo, f"freq-{kind}", log)
        for q, v in res.items():
            src = qmap.get(q) or qmap.get(q.strip())
            if src is not None:
                out[src] = v
        log(f"  снято {len(out)}/{len(uniq)}")
    return out
