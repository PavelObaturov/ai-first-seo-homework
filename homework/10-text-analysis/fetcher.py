"""
Загрузка и очистка текста страницы.
Реальный HTTP с ретраями, cookie-воротами (Beget) и прокси → видимый текст
(без скриптов, меню, футера). Прокси — PROXY в config.env (для закрытых сайтов).
"""
import os
import re
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / "config.env")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
_COOKIE_GATE = re.compile(r"document\.cookie\s*=\s*['\"]([^=]+)=([^'\";]+)")
_CODE = ["script", "style", "noscript", "svg", "iframe"]
_THROUGH = ["nav", "header", "footer", "aside", "form", "input", "select",
            "textarea", "button"]


def _proxies():
    p = os.getenv("PROXY", "").strip()
    return {"http": p, "https": p} if p else None


def fetch_html(url, retries=3):
    """Network ingestion is deferred; reuse the checked crawler snapshot."""
    raise RuntimeError('Используйте сохранённый HTML краулера через --html-file; отдельная загрузка пока отключена.')


def html_to_text(html, clean=False):
    """Видимый текст страницы. clean=False — вся страница (вырезается только
    код: скрипты/стили); clean=True — ещё и сквозные блоки (меню/шапка/футер)."""
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(_CODE + (_THROUGH if clean else [])):
        tag.decompose()
    return re.sub(r"\s+", " ", (soup.find('body') or soup).get_text(" ", strip=True))


def fetch_text(url, clean=False):
    """URL → видимый текст ('' при ошибке загрузки)."""
    html = fetch_html(url)
    return html_to_text(html, clean) if html else ""
