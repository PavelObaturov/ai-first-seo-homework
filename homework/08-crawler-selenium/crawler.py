"""Compare the initial HTTP response with two DOM snapshots of one page."""
import hashlib
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

import requests
from bs4 import BeautifulSoup

from robots import Robots
from snapshots import write_new_json


AGENT = 'SEOAgencyCrawler'


def init_driver(driver_path, user_agent=None):
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service

    options = webdriver.ChromeOptions()
    options.add_argument('--headless=new')
    options.add_argument('--disable-background-networking')
    options.add_argument('--window-size=1024,768')
    if user_agent:
        options.add_argument('--user-agent=' + user_agent)
    return webdriver.Chrome(service=Service(str(Path(driver_path).resolve(strict=True))), options=options)


def save_page(folder, label, content, encoding=None):
    page = BeautifulSoup(content, 'html.parser', from_encoding=encoding)
    filename = label + '.html'
    (folder / filename).write_bytes(content)
    product_nodes = page.select('[itemtype]')
    return {'file': filename, 'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest(),
            'title': page.title.get_text(strip=True) if page.title else '',
            'h1': [node.get_text(' ', strip=True) for node in page.find_all('h1')],
            'product_microdata_nodes': sum(
                any(item.rstrip('/').endswith('/Product') for item in node['itemtype'].split())
                for node in product_nodes)}


def compare_url(url, driver_path, folder, scrolls, wait):
    import math
    url = urldefrag(url)[0]
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Укажите обычный HTTP(S)-адрес без данных входа.')
    if not 0 <= scrolls <= 20 or not math.isfinite(wait) or not 0 <= wait <= 30:
        raise ValueError('Допустимо 0–20 прокруток и пауза 0–30 секунд.')
    folder = Path(folder).resolve()
    if folder.exists():
        raise FileExistsError('Для результата нужна новая папка.')
    policy = Robots(url, user_agent=AGENT)
    if not policy.allowed(url):
        raise ValueError(policy.error or 'URL закрыт для краулера в robots.txt.')
    response = requests.get(url, headers={'User-Agent': AGENT}, allow_redirects=False, timeout=20)
    response.raise_for_status()
    if response.is_redirect or response.status_code != 200:
        raise ValueError(f'HTTP {response.status_code}. Укажите конечный адрес страницы.')
    if 'text/html' not in response.headers.get('Content-Type', '').lower():
        raise ValueError('Полученный документ не является HTML.')
    folder.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        staging = Path(tmp, 'result')
        staging.mkdir()
        snapshots = [save_page(staging, 'http', response.content)]
        with init_driver(driver_path, AGENT) as driver:
            driver.set_page_load_timeout(35)
            driver.get(url)
            if urldefrag(driver.current_url)[0] != url:
                raise ValueError('Браузер перешёл на другой URL. Сравнение остановлено.')
            time.sleep(wait)
            snapshots.append(save_page(staging, 'before_scroll', driver.page_source.encode('utf-8'), 'utf-8'))
            for i in range(scrolls):
                driver.execute_script('window.scrollTo(0, document.documentElement.scrollHeight)')
                time.sleep(wait)
                print(f'[SCROLL] {i + 1}')
            if urldefrag(driver.current_url)[0] != url:
                raise ValueError('После рендеринга изменился URL. Сравнение остановлено.')
            snapshots.append(save_page(staging, 'after_scroll', driver.page_source.encode('utf-8'), 'utf-8'))
            version = driver.capabilities['browserVersion']
        report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'url': url,
                  'http_status': response.status_code, 'browser': 'Chrome ' + version,
                  'wait_seconds': wait, 'scrolls': scrolls, 'snapshots': snapshots}
        write_new_json(staging / 'verification.json', report)
        staging.rename(folder)
    return report
