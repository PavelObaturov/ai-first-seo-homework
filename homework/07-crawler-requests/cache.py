"""
HTML-кэш: сохранение и загрузка по URL.
"""

import os
import hashlib
import json
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parent / "data" / "cache"


def _get_safe_filename(url):
    """Генерирует безопасное имя файла из URL."""
    return hashlib.md5(url.encode()).hexdigest() + ".html"


def get_cache_path(url, domain):
    """Возвращает путь к файлу кэша."""
    domain_dir = Path(CACHE_DIR) / domain.replace(":", "_")
    domain_dir.mkdir(parents=True, exist_ok=True)
    return domain_dir / _get_safe_filename(url)


def save_html_cache(url, html, domain):
    """Сохраняет HTML в кэш."""
    path = get_cache_path(url, domain)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


def load_html_cache(url, domain):
    """Загружает HTML из кэша или возвращает None."""
    path = get_cache_path(url, domain)
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return None


def _write_atomic(path, text):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as file:
            temporary = Path(file.name)
            file.write(text)
        os.replace(temporary,path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def save_fetch_cache(record, domain):
    html_path = get_cache_path(record['url'],domain)
    metadata = {key:value for key,value in record.items() if key!='html'}
    metadata['fetched_at'] = datetime.now(timezone.utc).isoformat()
    _write_atomic(html_path,record['html'])
    _write_atomic(html_path.with_suffix('.json'),json.dumps(metadata,ensure_ascii=False,indent=2))


def load_fetch_cache(url, domain):
    html_path=get_cache_path(url,domain)
    metadata_path=html_path.with_suffix('.json')
    if not html_path.exists() or not metadata_path.exists():
        return None
    try:
        record=json.loads(metadata_path.read_text(encoding='utf-8'))
        age=datetime.now(timezone.utc)-datetime.fromisoformat(record['fetched_at'])
        if not timedelta(0)<=age<timedelta(hours=24) or record['url']!=url:
            return None
        record['html']=html_path.read_text(encoding='utf-8')
        return record
    except (OSError,ValueError,KeyError,TypeError):
        return None
