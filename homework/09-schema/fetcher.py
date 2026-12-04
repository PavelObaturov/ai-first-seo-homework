"""
Загрузка HTML для проверки Schema.org.
Реальный HTTP с обработкой cookie-ворот (Beget и подобные), ретраями и прокси.
Прокси берётся из PROXY в config.env — для сайтов, закрытых для загран-трафика.
"""
import os
import re
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / "config.env")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
_COOKIE_GATE_RE = re.compile(r"document\.cookie\s*=\s*['\"]([^=]+)=([^'\";]+)")


def _proxies():
    p = os.getenv("PROXY", "").strip()
    return {"http": p, "https": p} if p else None


def fetch_html(url, retries=3):
    """Возвращает (html|None, status_code). Проходит cookie-заглушку, ретраит сеть/5xx."""
    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    px = _proxies()
    last = 0
    for attempt in range(1, retries + 1):
        try:
            r = session.get(url, timeout=30, proxies=px)
            last = r.status_code
            if len(r.content) < 2000 and "document.cookie" in r.text:   # cookie-ворота
                m = _COOKIE_GATE_RE.search(r.text)
                if m:
                    session.cookies.set(m.group(1), m.group(2))
                    r = session.get(url, timeout=30, proxies=px)
                    last = r.status_code
            if r.status_code >= 500:
                raise requests.RequestException(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r.text, r.status_code
        except requests.RequestException as e:
            resp = getattr(e, "response", None)
            if resp is not None and resp.status_code < 500:
                return None, resp.status_code
            if attempt < retries:
                time.sleep(2 * attempt)
    return None, last
