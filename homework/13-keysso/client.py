"""Клиент Keys.so API (https://api.keys.so).

Токен берётся из configs/keysso/.env проекта (KEYSSO_TOKEN);
поддерживается и прод-раскладка config/keysso/.env.
Учитывает лимит API: 10 запросов за 10 секунд.

Использование:
    from client import KeysoClient
    api = KeysoClient()
    rows = api.fetch_all("/report/simple/organic/keywords",
                         {"domain": "example.ru", "base": "msk"})
"""

import hashlib
import json
import os
import time
from collections import deque
from pathlib import Path

import requests

BASE_URL = "https://api.keys.so"
_ROOT = Path(__file__).resolve().parents[2]
# учебная раскладка (configs/) и прод-раскладка (config/) — берём первую существующую
_ENV_CANDIDATES = (_ROOT / "configs" / "keysso" / ".env",
                   _ROOT / "config" / "keysso" / ".env")
CONFIG_ENV = next((p for p in _ENV_CANDIDATES if p.exists()), _ENV_CANDIDATES[0])

# Кэш GET-ответов API: экономит квоту и время при пересборках (матрица 200 фраз
# при повторном прогоне в тот же день отдаётся из кэша). Позиции — скоропортящиеся,
# поэтому TTL короткий; KEYSSO_CACHE=off отключает, KEYSSO_CACHE_TTL_HOURS меняет срок.
CACHE_DIR = Path(__file__).resolve().parents[2] / "tmp" / "keysso_api_cache"
CACHE_TTL_H = float(os.environ.get("KEYSSO_CACHE_TTL_HOURS", "24"))
CACHE_ON = os.environ.get("KEYSSO_CACHE", "on").lower() not in ("off", "0", "false")

# Региональные базы (параметр base). По умолчанию msk (Яндекс: Москва).
BASES = {
    "msk": "Яндекс: Москва", "gru": "Google: Москва", "spb": "Яндекс: Санкт-Петербург",
    "gny": "Google: New York", "gkv": "Google: Киев", "mns": "Яндекс: Минск",
    "gmns": "Google: Минск", "zen": "Дзен", "rnd": "Яндекс: Ростов-на-Дону",
    "ekb": "Яндекс: Екатеринбург", "ufa": "Яндекс: Уфа", "sar": "Яндекс: Саратов",
    "krr": "Яндекс: Краснодар", "prm": "Яндекс: Пермь", "sam": "Яндекс: Самара",
    "kry": "Яндекс: Красноярск", "oms": "Яндекс: Омск", "kzn": "Яндекс: Казань",
    "che": "Яндекс: Челябинск", "nsk": "Яндекс: Новосибирск", "nnv": "Яндекс: Н. Новгород",
    "vlg": "Яндекс: Волгоград", "vrn": "Яндекс: Воронеж", "tmn": "Яндекс: Тюмень",
    "tom": "Яндекс: Томск",
}


def load_token(config_path: str | Path | None = None) -> str:
    token = os.environ.get("KEYSSO_TOKEN")
    if token and token.strip():
        return token.strip()
    env_path = Path(config_path).expanduser() if config_path else CONFIG_ENV
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line.startswith("KEYSSO_TOKEN="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                if value:
                    return value
    raise RuntimeError(
        f"Токен не найден. Добавь KEYSSO_TOKEN=... в {env_path} "
        "(токен — в личном кабинете keys.so, блок API)."
    )


class RateLimiter:
    """Не больше `limit` запросов за скользящее окно `window` секунд."""

    def __init__(self, limit: int = 10, window: float = 10.0):
        self.limit = limit
        self.window = window
        self.calls: deque[float] = deque()

    def wait(self):
        now = time.monotonic()
        while self.calls and now - self.calls[0] > self.window:
            self.calls.popleft()
        if len(self.calls) >= self.limit:
            sleep_for = self.window - (now - self.calls[0]) + 0.05
            time.sleep(max(sleep_for, 0))
            now = time.monotonic()
            while self.calls and now - self.calls[0] > self.window:
                self.calls.popleft()
        self.calls.append(time.monotonic())


class KeysoClient:
    def __init__(self, token: str | None = None, timeout: int = 60, max_retries: int = 3,
                 config_path: str | Path | None = None):
        self.token = token.strip() if token and token.strip() else load_token(config_path)
        self.timeout = timeout
        self.max_retries = max_retries
        self.limiter = RateLimiter()
        self.session = requests.Session()
        self.session.headers["X-Keyso-TOKEN"] = self.token

    def get(self, path: str, params: dict | None = None,
            prepare_timeout: float = 360.0) -> dict:
        """Один GET-запрос с rate-limit и повторами на 429/5xx.

        Код 202 = «сервер подготавливает отчёт» (до ~5 минут) — ждём и повторяем.
        """
        cache_file = None
        if CACHE_ON and path.startswith("/report/simple/"):
            key = hashlib.sha256(
                (path + "|" + json.dumps(params or {}, sort_keys=True,
                                         ensure_ascii=False)).encode()).hexdigest()
            cache_file = CACHE_DIR / f"{key}.json"
            if cache_file.exists() and \
                    time.time() - cache_file.stat().st_mtime < CACHE_TTL_H * 3600:
                try:
                    return json.loads(cache_file.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    pass

        url = BASE_URL + path
        prepare_deadline = time.monotonic() + prepare_timeout
        attempt = 0
        while attempt < self.max_retries:
            attempt += 1
            self.limiter.wait()
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.exceptions.RequestException as e:
                if attempt < self.max_retries:
                    print(f"  сеть недоступна на {path} ({type(e).__name__}), повтор...")
                    time.sleep(5 * attempt)
                    continue
                raise RuntimeError(f"Сеть недоступна на {path}: {e}")
            if resp.status_code == 200:
                data = resp.json()
                if cache_file is not None:
                    try:
                        CACHE_DIR.mkdir(parents=True, exist_ok=True)
                        cache_file.write_text(json.dumps(data, ensure_ascii=False),
                                              encoding="utf-8")
                    except OSError:
                        pass
                return data
            if resp.status_code == 202:
                if time.monotonic() > prepare_deadline:
                    raise RuntimeError(f"Отчёт {path} не подготовился за {prepare_timeout:.0f} сек")
                print(f"  сервер готовит отчёт {path}, жду 15 сек...")
                time.sleep(15)
                attempt -= 1  # ожидание подготовки не считаем попыткой
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < self.max_retries:
                    retry_after = resp.headers.get("Retry-After", "")
                    delay = float(retry_after) if retry_after.replace(".", "", 1).isdigit() else 5 * attempt
                    time.sleep(min(max(delay, 0), 120))
                    continue
            if resp.status_code in (401, 402, 403):
                reason = {
                    401: "токен не принят",
                    402: "операция недоступна на тарифе или исчерпан лимит",
                    403: "доступ запрещён",
                }[resp.status_code]
                raise RuntimeError(
                    f"{resp.status_code} на {path}: {reason}; проверь токен, тариф и /limits/all."
                )
            raise RuntimeError(f"{resp.status_code} на {path}: {resp.text[:300]}")
        raise RuntimeError(f"Не удалось получить {path} после {self.max_retries} попыток")

    def post(self, path: str, json: dict | None = None, params: dict | None = None) -> dict:
        for attempt in range(1, self.max_retries + 1):
            self.limiter.wait()
            try:
                resp = self.session.post(BASE_URL + path, json=json, params=params, timeout=self.timeout)
            except requests.exceptions.RequestException as e:
                if attempt < self.max_retries:
                    print(f"  сеть недоступна на {path} ({type(e).__name__}), повтор...")
                    time.sleep(5 * attempt)
                    continue
                raise RuntimeError(f"Сеть недоступна на {path}: {e}")
            if resp.status_code == 200:
                return resp.json()
            if (resp.status_code == 429 or resp.status_code >= 500) and attempt < self.max_retries:
                retry_after = resp.headers.get("Retry-After", "")
                delay = float(retry_after) if retry_after.replace(".", "", 1).isdigit() else 5 * attempt
                time.sleep(min(max(delay, 0), 120))
                continue
            if resp.status_code in (401, 402, 403):
                raise RuntimeError(
                    f"{resp.status_code} на {path}: проверь токен, тариф и /limits/all."
                )
            raise RuntimeError(f"{resp.status_code} на {path}: {resp.text[:300]}")
        raise RuntimeError(f"Не удалось выполнить POST {path} после {self.max_retries} попыток")

    def fetch_all(self, path: str, params: dict | None = None,
                  per_page: int = 100, max_rows: int | None = None,
                  progress: bool = True, prepare_timeout: float = 360.0) -> list[dict]:
        """Выкачивает все страницы отчёта (поля ответа: data, last_page).

        max_rows — мягкий потолок строк (страница докачивается целиком).
        prepare_timeout — сколько ждать «сервер готовит отчёт» (202) на странице.
        """
        if not 1 <= per_page <= 500:
            raise ValueError("per_page должен быть от 1 до 500")
        if max_rows is not None and max_rows < 1:
            raise ValueError("max_rows должен быть положительным")
        params = dict(params or {})
        params.setdefault("per_page", per_page)
        params["page"] = 1
        first = self.get(path, params, prepare_timeout=prepare_timeout)
        rows: list[dict] = []
        seen: set[str] = set()

        def add_page(page_rows):
            for row in page_rows or []:
                if all(key in row for key in ("word", "url", "pos")):
                    identity = json.dumps([row.get("word"), row.get("url"), row.get("pos")],
                                          ensure_ascii=False)
                else:
                    identity = json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
                if identity not in seen:
                    seen.add(identity)
                    rows.append(row)

        add_page(first.get("data", []))
        last_page = int(first.get("last_page") or 1)
        total = first.get("total")
        if progress and last_page > 1:
            print(f"  {path}: страниц {last_page}, всего строк {total}")
        for page in range(2, last_page + 1):
            if max_rows is not None and len(rows) >= max_rows:
                break
            params["page"] = page
            add_page(self.get(path, params, prepare_timeout=prepare_timeout).get("data", []))
            if progress and (page % 10 == 0 or page == last_page):
                print(f"  {path}: {page}/{last_page} страниц, {len(rows)} строк")
        return rows[:max_rows] if max_rows is not None else rows

    def wait_job(self, state_path: str, timeout: float = 600.0, interval: float = 10.0,
                 done=(10,), error=(2,)) -> dict:
        """Опрос async-задания: state 1 в обработке, 2 ошибка, 10 готов."""
        deadline = time.monotonic() + timeout
        while True:
            st = self.get(state_path)
            state = st.get("state")
            if state in done:
                return st
            if state in error:
                raise RuntimeError(f"Задание {state_path} завершилось ошибкой (state={state})")
            if time.monotonic() > deadline:
                raise RuntimeError(f"Задание {state_path} не готово за {timeout:.0f} сек")
            print(f"  обработка: state={state}, {st.get('progress') or 0}%")
            time.sleep(interval)

    def limits(self) -> dict:
        """Остатки лимитов по инструментам тарифа."""
        return self.get("/limits/all")
