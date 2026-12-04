"""Reproducible lesson 08 exercise with a real browser and a local catalogue."""
import json
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

import requests
from bs4 import BeautifulSoup


PAGE = """<!doctype html><html lang="ru"><meta charset="utf-8">
<title>Учебный каталог</title><style>li { min-height: 110vh }</style>
<h1>Учебный каталог</h1><ul id="catalog"></ul>
<script>
const catalog = document.querySelector('#catalog');
function addItem() {
  const item = document.createElement('li');
  item.textContent = 'Учебная модель ' + (catalog.children.length + 1);
  catalog.appendChild(item);
}
addItem();
addEventListener('scroll', () => {
  if (Math.ceil(scrollY + innerHeight) >= document.documentElement.scrollHeight - 2)
    addItem();
});
</script></html>"""


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def save_snapshot(folder, label, content):
    (folder / (label + '.html')).write_bytes(content)
    page = BeautifulSoup(content.decode('utf-8'), 'html.parser')
    return {'file': label + '.html', 'bytes': len(content),
            'items': [li.get_text(strip=True) for li in page.select('#catalog > li')]}


def run_demo(driver_path, output_folder):
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait

    driver_path = Path(driver_path).resolve(strict=True)
    output_folder = Path(output_folder)
    output_folder.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as root:
        Path(root, 'index.html').write_bytes(PAGE.encode('utf-8'))
        handler = partial(QuietHandler, directory=root)
        with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f'http://127.0.0.1:{server.server_port}/index.html'
                with requests.Session() as session:
                    session.trust_env = False
                    response = session.get(url, timeout=10)
                    response.raise_for_status()
                snapshots = [save_snapshot(output_folder, 'http', response.content)]
                options = webdriver.ChromeOptions()
                options.add_argument('--headless=new')
                options.add_argument('--disable-background-networking')
                options.add_argument('--window-size=1024,768')
                with webdriver.Chrome(service=Service(str(driver_path)), options=options) as browser:
                    browser.set_page_load_timeout(20)
                    browser.get(url)
                    wait = WebDriverWait(browser, 8)
                    selector = '#catalog > li'
                    wait.until(lambda d: d.find_elements(By.CSS_SELECTOR, selector))
                    title = browser.title
                    version = browser.capabilities['browserVersion']
                    snapshots.append(save_snapshot(output_folder, 'dom_before_scroll',
                                                   browser.page_source.encode('utf-8')))
                    for count in range(1, 4):
                        browser.execute_script('window.scrollTo(0, document.documentElement.scrollHeight)')
                        wait.until(lambda d: len(d.find_elements(By.CSS_SELECTOR, selector)) == count + 1)
                        print(f'[SCROLL] {count}')
                    snapshots.append(save_snapshot(output_folder, 'dom_after_3_scrolls',
                                                   browser.page_source.encode('utf-8')))
            finally:
                server.shutdown()
                thread.join()
    sizes = [row['bytes'] for row in snapshots]
    counts = [len(row['items']) for row in snapshots]
    passed = title == 'Учебный каталог' and counts == [0, 1, 4] and sizes[0] < sizes[1] < sizes[2]
    report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'scope': 'local JS teaching fixture',
              'browser': 'Chrome ' + version, 'title': title, 'http_status': response.status_code,
              'scrolls': 3, 'snapshots': snapshots, 'passed': passed}
    (output_folder / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                                    encoding='utf-8')
    if not passed:
        raise ValueError(f'Unexpected fixture results: items={counts}, bytes={sizes}, title={title!r}')
    return report
