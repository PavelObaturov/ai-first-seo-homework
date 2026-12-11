"""Выгрузка отчёта «Ссылки» из интерфейса Google Search Console.

Search Console API ссылки не отдаёт: ни внешние, ни внутренние, ни анкоры.
Раздел «Ссылки» есть только в интерфейсе, и данные из него достаются одним
способом — экспортом таблицы. Этот модуль делает экспорт за тебя.

Как работает:
1. Поднимает обычный Chrome со своим профилем configs/gsc/chrome-profile и
   портом отладки (CDP). Если на этом порту Chrome уже открыт — подключается
   к нему и второй не запускает.
2. Playwright подключается к этому Chrome (connect_over_cdp). Это настоящий
   Chrome, а не браузер Playwright: Google пускает в него без капчи, а
   `playwright install` не нужен.
3. Открывает в нём таблицу ссылок (страница drilldown). Здесь при первом
   запуске ждёт, пока ты войдёшь в Google, и проверяет, что ресурс подтверждён.
4. Берёт со страницы токен сессии и скачивает три таблицы запросами из этой
   же страницы — с её куками, как это делает кнопка «Экспортировать».

Почему не нажимаем кнопку. Кнопка «Экспортировать → Скачать как таблицу
Excel» — это просто переход по адресу
    /search-console/export/links?resource_id=…&type=…&request_type=4&at=<токен>
Нажатие через автоматизацию срабатывает через раз: Chrome то не начинает
скачивание, то начинает, но Playwright его не видит. Прямой запрос того же
адреса отдаёт тот же xlsx каждый раз. Токен `at` — защита от подделки
запросов (XSRF), Google кладёт его в страницу (WIZ_global_data.SNlM0e);
без него сервер отвечает 400.

Первый запуск: в окне Chrome войди в Google-аккаунт, у которого есть доступ
к ресурсу в GSC. Скрипт ждёт LOGIN_WAIT_S секунд. Дальше вход хранится в
профиле. Chrome после выгрузки не закрывается: сессия нужна следующему запуску.

Мок-режима нет: без входа в Google ничего не выгрузится.
"""

import base64
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import quote

import requests

DRILLDOWN = "https://search.google.com/search-console/links/drilldown"
EXPORT = "https://search.google.com/search-console/export/links"
REQUEST_TYPE_XLSX = 4       # 4 = «Скачать как таблицу Excel»
DEFAULT_CDP_PORT = 9333
PAGE_TIMEOUT_MS = 60000
LOGIN_WAIT_S = 300          # сколько ждать входа в Google при первом запуске

# type в адресе отчёта, имя сырого файла, имя вкладки в итоговом Excel
LINK_REPORTS = [
    ("EXTERNAL", "external", "Целевые страницы"),
    ("DOMAIN", "domain", "Ссылающиеся сайты"),
    ("ANCHOR_TEXT", "anchor_text", "Тексты ссылок"),
]

# Скачивание внутри страницы: fetch с куками сессии, ответ — в base64
FETCH_JS = """async (url) => {
  const r = await fetch(url, {credentials: 'include'});
  const buf = new Uint8Array(await r.arrayBuffer());
  let bin = '';
  for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
  return {status: r.status, type: r.headers.get('content-type') || '', b64: btoa(bin)};
}"""


class SessionLost(RuntimeError):
    """Google просит войти: без входа выгружать нечего."""


# ---------------------------------------------------------------- Chrome

def find_chrome():
    """chrome.exe: из переменной CHROME_PATH или из стандартных мест Windows."""
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        os.environ.get("CHROME_PATH", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(local, "Google", "Chrome", "Application", "chrome.exe") if local else "",
    ]
    for path in candidates:
        if path and Path(path).exists():
            return Path(path)
    raise RuntimeError("Не найден Google Chrome. Установи его или укажи путь "
                       "к chrome.exe в переменной окружения CHROME_PATH.")


def cdp_url(port):
    return f"http://127.0.0.1:{port}"


def chrome_ready(port):
    try:
        return requests.get(f"{cdp_url(port)}/json/version", timeout=2).status_code == 200
    except requests.RequestException:
        return False


def launch_chrome(profile_dir, port):
    """Поднимает Chrome с портом отладки. Если порт уже слушает Chrome — подключаемся к нему."""
    if chrome_ready(port):
        print(f"   Chrome уже открыт на порту {port}, подключаюсь к нему")
        return
    profile_dir = Path(profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    subprocess.Popen([
        str(find_chrome()),
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        # без этого флага Google иногда не пускает в аккаунт: видит автоматизацию
        "--disable-blink-features=AutomationControlled",
    ])
    for _ in range(30):
        if chrome_ready(port):
            print(f"   Chrome запущен, профиль: {profile_dir}")
            return
        time.sleep(1)
    raise RuntimeError(f"Chrome не открыл порт отладки {port} за 30 секунд")


# ---------------------------------------------------------------- страница GSC

def drilldown_url(site_url, report_type):
    """Таблица ссылок в интерфейсе. site_url — как в GSC: sc-domain:site.ru или https://site.ru/."""
    return f"{DRILLDOWN}?resource_id={quote(site_url, safe='')}&type={report_type}&target=&domain="


def export_url(site_url, report_type, token):
    """Тот же адрес, куда ведёт «Экспортировать → Скачать как таблицу Excel»."""
    return (f"{EXPORT}?resource_id={quote(site_url, safe='')}&type={report_type}"
            f"&target&domain&request_type={REQUEST_TYPE_XLSX}&at={quote(token, safe=':')}")


def on_login_page(page):
    url = page.url or ""
    if "accounts.google.com" in url:
        return True
    if "search.google.com/search-console" in url:
        return False
    try:
        text = page.locator("body").inner_text(timeout=5000)[:800].lower()
    except Exception:
        return False
    return "войдите" in text or "sign in" in text


def open_report(page, site_url, login_wait_s=LOGIN_WAIT_S):
    """Открывает таблицу ссылок, при необходимости ждёт вход. Возвращает токен сессии."""
    url = drilldown_url(site_url, "EXTERNAL")
    page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)

    deadline = time.time() + login_wait_s
    told = False
    while on_login_page(page):
        if time.time() > deadline:
            raise SessionLost(f"за {login_wait_s} с вход в Google не выполнен")
        if not told:
            print("   Войди в окне Chrome в Google-аккаунт с доступом к ресурсу в GSC. Жду...")
            told = True
        time.sleep(2)
    if told:
        print("   Вход выполнен")
    if "links/drilldown" not in (page.url or ""):
        # после входа Google часто уводит на главную консоли
        page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
    if "not-verified" in (page.url or ""):
        raise RuntimeError(f"ресурс {site_url} не подтверждён для аккаунта в этом Chrome — "
                           "отчёт «Ссылки» ему недоступен")

    for _ in range(20):
        token = page.evaluate("() => (window.WIZ_global_data || {}).SNlM0e || null")
        if token:
            return token
        time.sleep(1)
    raise RuntimeError("на странице отчёта нет токена сессии (WIZ_global_data.SNlM0e): похоже, "
                       "Google поменял интерфейс. Выгрузи таблицы вручную кнопкой «Экспортировать»")


def download_xlsx(page, url):
    """Скачивает xlsx запросом из страницы GSC. Возвращает байты файла."""
    answer = page.evaluate(FETCH_JS, url)
    data = base64.b64decode(answer["b64"])
    if answer["status"] != 200 or data[:2] != b"PK":   # xlsx — это zip, начинается с PK
        raise RuntimeError(f"ответ {answer['status']} {answer['type'][:40]}, а не xlsx")
    return data


def read_gsc_xlsx(path):
    """Первый лист выгрузки GSC: первая строка — заголовки. Целые числа из 12.0 → 12."""
    import openpyxl

    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = list(book[book.sheetnames[0]].iter_rows(values_only=True))
    book.close()
    if not rows:
        return []
    headers = [str(cell or "").strip() for cell in rows[0]]
    parsed = []
    for raw in rows[1:]:
        if raw[0] is None or str(raw[0]).strip() == "":
            continue
        item = {}
        for header, value in zip(headers, raw):
            if not header:
                continue
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            item[header] = value
        parsed.append(item)
    return parsed


def fetch_links(site_url, raw_dir, profile_dir, file_prefix, port=DEFAULT_CDP_PORT):
    """Скачивает три таблицы внешних ссылок.

    Возвращает ({вкладка: строки}, {вкладка: статус}). Статус: saved / empty / fail.
    Сбой одной таблицы не останавливает остальные (одна повторная попытка).
    """
    import warnings

    # openpyxl ругается на xlsx от Google («no default style») — на данные это не влияет
    warnings.filterwarnings("ignore", message="Workbook contains no default style")
    launch_chrome(profile_dir, port)
    from playwright.sync_api import sync_playwright

    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    sheets, status = {}, {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url(port))
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        try:
            token = open_report(page, site_url)
            for report_type, file_name, title in LINK_REPORTS:
                dest = raw_dir / f"{file_prefix}_{file_name}.xlsx"
                sheets[title], status[title] = [], "fail"
                for attempt in (1, 2):
                    try:
                        dest.write_bytes(download_xlsx(page, export_url(site_url, report_type, token)))
                        sheets[title] = read_gsc_xlsx(dest)
                        status[title] = "saved" if sheets[title] else "empty"
                        break
                    except Exception as error:
                        print(f"   [!] {title}, попытка {attempt}: {str(error)[:200]}")
                        time.sleep(3)
                shown = {"saved": f"{len(sheets[title])} строк, файл {dest.name}",
                         "empty": "в GSC нет данных", "fail": "не выгружена"}[status[title]]
                print(f"   {title}: {shown}")
        finally:
            page.close()
    return sheets, status
