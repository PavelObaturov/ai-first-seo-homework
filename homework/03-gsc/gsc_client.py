"""Read-only GSC client, adapted locally from course snapshot 38fb8c1.

Original files remain unchanged. Later modules can still call the course API.
"""
from pathlib import Path
import hashlib
import json
import math
import os
import tempfile

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]
PAGE_SIZE = 25000
REPORTS = [
    ("Запросы", ["query"]), ("Страницы", ["page"]),
    ("Запрос+Страница", ["query", "page"]), ("Динамика", ["date"]),
    ("Устройства", ["device"]), ("Страны", ["country"]),
    ("Вид в выдаче", ["searchAppearance"]),
]


class GSCError(RuntimeError):
    """Safe message: no raw OAuth/HTTP responses or credentials."""


def save_private_json(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def authenticate(config_dir):
    """Use existing local credentials; no implicit interactive login."""
    config_dir = Path(config_dir)
    sa_path, token_path = config_dir / "service_account.json", config_dir / "token.json"
    if not sa_path.exists() and not token_path.exists():
        raise GSCError(f"Нет доступа GSC в {config_dir}: нужен token.json или service_account.json.")
    from googleapiclient.discovery import build
    try:
        if sa_path.exists():
            from google.oauth2 import service_account
            creds = service_account.Credentials.from_service_account_file(str(sa_path), scopes=SCOPES)
        else:
            from google.oauth2.credentials import Credentials
            from google.auth.transport.requests import Request
            creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
            if not creds.valid:
                if not creds.refresh_token:
                    raise GSCError("Токен GSC недействителен и не содержит refresh_token; нужна авторизация.")
                creds.refresh(Request())
                save_private_json(token_path, creds.to_json())
        import httplib2
        from google_auth_httplib2 import AuthorizedHttp
        transport = AuthorizedHttp(creds, http=httplib2.Http(timeout=30))
        return build("searchconsole", "v1", http=transport, cache_discovery=False,
                     static_discovery=True)
    except GSCError:
        raise
    except Exception as error:
        raise GSCError(f"Не удалось подготовить доступ GSC ({type(error).__name__}); "
                       "проверьте локальные файлы и авторизацию.") from None


def _execute(request):
    try:
        result = request.execute(num_retries=0)
    except Exception as error:
        status = getattr(getattr(error, "resp", None), "status", None)
        if isinstance(status, int):
            reasons = {401: "нужна повторная авторизация", 403: "проверьте API, права аккаунта и ресурс",
                       404: "ресурс не найден", 429: "достигнут лимит API"}
            raise GSCError(f"HTTP {status}: {reasons.get(status, 'запрос API не выполнен')}.") from None
        raise GSCError(f"Запрос GSC не выполнен ({type(error).__name__}).") from None
    if not isinstance(result, dict) or "error" in result:
        raise GSCError("Неожиданный формат ответа GSC.")
    return result


def list_sites(service):
    payload = _execute(service.sites().list())
    sites = payload.get("siteEntry", [])
    if not isinstance(sites, list) or any(not isinstance(s, dict) or
        not isinstance(s.get("siteUrl"), str) or not isinstance(s.get("permissionLevel"), str)
        for s in sites):
        raise GSCError("Неожиданный список ресурсов GSC.")
    return [(s["siteUrl"], s["permissionLevel"]) for s in sites]


def _query(service, site_url, body):
    return _execute(service.searchanalytics().query(siteUrl=site_url, body=body))


def _metric(row, key):
    value = row.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise GSCError(f"Неожиданная метрика GSC: {key}.")
    if key == "ctr" and value > 1:
        raise GSCError("CTR GSC должен быть долей от 0 до 1.")
    return value


def fetch_report(service, site_url, start_date, end_date, dimensions, limit=None, metadata=None):
    """Bound upstream rowLimit. Pagination does not prove completeness."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    rows, start_row, seen_pages, seen_keys = [], 0, set(), set()
    while limit is None or len(rows) < limit:
        want = PAGE_SIZE if limit is None else min(PAGE_SIZE, limit - len(rows))
        body = {"startDate": start_date, "endDate": end_date, "dimensions": dimensions,
                "rowLimit": want, "startRow": start_row, "type": "web", "dataState": "final"}
        payload = _query(service, site_url, body)
        batch = payload.get("rows", [])
        if not isinstance(batch, list) or len(batch) > want:
            raise GSCError("Некорректная страница GSC или API не соблюдает ограничение строк.")
        if metadata is not None:
            metadata["requests"] = metadata.get("requests", 0) + 1
            metadata["response_aggregation_type"] = payload.get("responseAggregationType")
        if not batch:
            break
        fingerprint = hashlib.sha256(json.dumps(batch, sort_keys=True).encode()).hexdigest()
        if fingerprint in seen_pages:
            raise GSCError("GSC повторяет страницу пагинации; выгрузка остановлена.")
        seen_pages.add(fingerprint)
        for item in batch:
            if not isinstance(item, dict):
                raise GSCError("Некорректная строка GSC.")
            keys = item.get("keys", [])
            if not isinstance(keys, list) or len(keys) != len(dimensions) or any(not isinstance(k, str) for k in keys):
                raise GSCError("Ключи строки GSC не соответствуют запрошенным разрезам.")
            signature = tuple(keys)
            if signature in seen_keys:
                raise GSCError("Повтор ключей GSC между строками; результат нестабилен.")
            seen_keys.add(signature)
            rows.append({**dict(zip(dimensions, keys)), **{key: _metric(item, key)
                         for key in ("clicks", "impressions", "ctr", "position")}})
        start_row += len(batch)
        if len(batch) < want or not dimensions:
            break
    if metadata is not None:
        metadata.update({"rows": len(rows), "limit": limit,
                         "limit_reached": limit is not None and len(rows) >= limit})
    return rows


def get_sitemaps(service, site_url):
    payload = _execute(service.sitemaps().list(siteUrl=site_url))
    maps = payload.get("sitemap", [])
    if not isinstance(maps, list):
        raise GSCError("Некорректный список Sitemaps GSC.")
    rows = []
    for item in maps:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise GSCError("Некорректная запись Sitemaps GSC.")
        try:
            submitted = sum(int(c.get("submitted", 0)) for c in item.get("contents", []))
        except (TypeError, ValueError, AttributeError):
            raise GSCError("Некорректное число URL в Sitemap.") from None
        rows.append({"path": item["path"], "type": item.get("type"),
            "last_submitted": item.get("lastSubmitted"), "last_downloaded": item.get("lastDownloaded"),
            "is_pending": item.get("isPending"), "urls_submitted": submitted,
            "errors": item.get("errors"), "warnings": item.get("warnings")})
    return rows


def get_all_reports(site_url, start_date, end_date, config_dir=None, limit=None, metadata=None):
    """Course report dictionary, with separate optional status metadata."""
    service = authenticate(config_dir)
    reports, meta = {}, metadata if metadata is not None else {}
    meta["reports"] = {}
    jobs = [("Итоги API", [], 1)] + [(name, dims, limit) for name, dims in REPORTS]
    for name, dims, cap in jobs:
        info = meta["reports"][name] = {}
        try:
            rows = fetch_report(service, site_url, start_date, end_date, dims, limit=cap, metadata=info)
            info["status"] = "ok" if rows else "empty"
            if name == "Итоги API":
                meta["totals"] = rows[0] if rows else None
            else:
                reports[name] = rows
        except GSCError as error:
            info.update({"status": "error", "reason": str(error)})
            if name == "Итоги API":
                meta["totals"] = None
            else:
                reports[name] = []
    info = meta["reports"]["Sitemaps"] = {}
    try:
        maps = get_sitemaps(service, site_url)
        reports["Sitemaps"] = maps if limit is None else maps[:limit]
        info.update({"status": "ok" if maps else "empty", "rows": len(reports["Sitemaps"]),
                     "available_in_response": len(maps), "requests": 1,
                     "limit_reached": limit is not None and len(maps) > limit})
    except GSCError as error:
        reports["Sitemaps"] = []
        info.update({"status": "error", "reason": str(error)})
    return reports
