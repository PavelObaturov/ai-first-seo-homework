"""
Режим 2 — семантика по конкретному URL, отдельно из Google и из Яндекса.

Источники — вебмастера СВОИХ подтверждённых сайтов (keys.so не используем):
  Google — Search Console, Search Analytics: запросы по фильтру page = URL;
  Яндекс — Вебмастер, query-analytics/list: запросы по фильтру URL.

Доступы в config.env скилла:
  GSC_CONFIG_DIR             — папка с token.json (Google);
  YANDEX_WEBMASTER_TOKEN     — OAuth-токен Яндекс.Вебмастера;
  YANDEX_WEBMASTER_USER_ID   — user_id владельца токена.
"""
import os
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / "config.env")
GSC_SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]


# --------------------------------------------------------------- Google (GSC)
def gsc_service():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    cfg = Path(os.getenv("GSC_CONFIG_DIR") or "configs/gsc")
    creds = Credentials.from_authorized_user_file(str(cfg / "token.json"), GSC_SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return build("searchconsole", "v1", credentials=creds)


def gsc_queries(service, site, url, months=6):
    """Запросы, по которым URL показывался в Google. [{query, clicks, impressions, ctr, position}]."""
    end = date.today()
    start = end - timedelta(days=30 * months)
    rows, start_row = [], 0
    while True:
        body = {
            "startDate": start.isoformat(), "endDate": end.isoformat(),
            "dimensions": ["query"], "rowLimit": 25000, "startRow": start_row,
            "dimensionFilterGroups": [{"filters": [
                {"dimension": "page", "operator": "equals", "expression": url}]}],
        }
        resp = service.searchanalytics().query(siteUrl=site, body=body).execute()
        batch = resp.get("rows", [])
        for r in batch:
            rows.append({
                "query": r["keys"][0],
                "clicks": int(r.get("clicks", 0)),
                "impressions": int(r.get("impressions", 0)),
                "ctr": round(r.get("ctr", 0) * 100, 2),
                "position": round(r.get("position", 0), 1),
            })
        if len(batch) < 25000:
            break
        start_row += len(batch)
    rows.sort(key=lambda x: x["impressions"], reverse=True)
    return rows


# --------------------------------------------------------------- Яндекс (Вебмастер)
def _yandex_creds():
    return os.getenv("YANDEX_WEBMASTER_TOKEN"), os.getenv("YANDEX_WEBMASTER_USER_ID")


def yandex_queries(host, url):
    """Запросы, по которым URL показывался в Яндексе. [{query, clicks, impressions, ctr}].

    host — host_id вида https:site.ru:443; фильтр по пути URL (TEXT_CONTAINS)."""
    tok, uid = _yandex_creds()
    if not tok or not uid or not host:
        return []
    path = urlparse(url if "://" in url else "https://" + url).path or "/"
    endpoint = (f"https://api.webmaster.yandex.net/v4/user/{uid}"
                f"/hosts/{host}/query-analytics/list")
    headers = {"Authorization": f"OAuth {tok}", "Content-Type": "application/json"}
    rows, offset = [], 0
    while True:
        body = {
            "offset": offset, "limit": 500,
            "device_type_indicator": "ALL", "text_indicator": "QUERY",
            "filters": {"text_filters": [
                {"text_indicator": "URL", "operation": "TEXT_CONTAINS", "value": path}]},
        }
        r = requests.post(endpoint, headers=headers, json=body, timeout=60)
        if r.status_code != 200:
            print(f"  [WARN] Яндекс query-analytics: HTTP {r.status_code} {r.text[:120]}")
            break
        items = r.json().get("text_indicator_to_statistics", [])
        for it in items:
            stats = it.get("statistics", [])
            clk = sum(s["value"] for s in stats if s["field"] == "CLICKS")
            imp = sum(s["value"] for s in stats if s["field"] == "IMPRESSIONS")
            rows.append({
                "query": it["text_indicator"]["value"],
                "clicks": int(clk),
                "impressions": int(imp),
                "ctr": round(clk / imp * 100, 2) if imp else 0.0,
            })
        if len(items) < 500:
            break
        offset += len(items)
    rows.sort(key=lambda x: x["impressions"], reverse=True)
    return rows
