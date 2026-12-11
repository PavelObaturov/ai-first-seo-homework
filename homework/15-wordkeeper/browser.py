# -*- coding: utf-8 -*-
"""Word-Keeper через браузер: парсинг фраз из Wordstat (расширение).

Инструмента «Парсинг фраз из Wordstat» в публичном API НЕТ — доступен только
из кабинета. Здесь он автоматизирован Playwright'ом по перехваченному потоку:

    POST /login          login, password, auth, csrf_token
    POST /task/get_base  data=<urlencoded>:
         type=new_task, core_sbor=get_base, core_name=..., core_zapros[]=фразы,
         stoplist=0, core_stoplist_text=<минус-слова>, core_region[]=<id региона>
    затем проект появляется в /core, по готовности — вкладка «Выгрузка» → CSV

Особенности:
  * по каждой поданной фразе собирается ДО 2000 фраз из Wordstat;
  * за раз можно подать до 500 фраз и до 500 минус-слов;
  * стоимость: 1 лимит = 1 поданная фраза (не собранная);
  * лимит активных проектов в аккаунте — 15, поэтому проект по умолчанию
    удаляется после выгрузки;
  * сессия хранится в state/profile — повторный логин обычно не нужен.
"""
from __future__ import annotations

import csv
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402

BASE = "https://word-keeper.ru"
PARSE_URL = f"{BASE}/core/parseword"
CORE_URL = f"{BASE}/core"


class BrowserError(RuntimeError):
    pass


def _ctx(pw, headless: bool = True):
    paths.BROWSER_PROFILE.mkdir(parents=True, exist_ok=True)
    return pw.chromium.launch_persistent_context(
        str(paths.BROWSER_PROFILE), headless=headless,
        viewport={"width": 1600, "height": 1100}, accept_downloads=True,
        user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"))


def _login_if_needed(page, log):
    if "login" not in page.url.lower():
        return
    login, pwd = paths.credentials()
    log("  вход в кабинет...")
    page.fill('input[name="login"]', login)
    page.fill('input[name="password"]', pwd)
    page.click('input[name="auth"]')
    time.sleep(5)
    if "login" in page.url.lower():
        raise BrowserError("логин не удался — проверь WORDKEEPER_LOGIN/PASSWORD")


def parse_phrases(phrases: list[str], region_id, minus_words: list[str] | None = None,
                  name: str | None = None, keep_project: bool = False,
                  headless: bool = True, timeout_min: int = 40,
                  log=print) -> list[dict]:
    """Запускает парсинг Wordstat и возвращает [{phrase, freq, words, kind}].

    kind: mine — исходная маска, wordstat — собранная фраза."""
    phrases = list(dict.fromkeys(p.strip() for p in phrases if p and p.strip()))
    if not phrases:
        return []
    if len(phrases) > 500:
        raise BrowserError("сервис принимает не более 500 уникальных масок")
    minus_words = list(dict.fromkeys(w.strip() for w in (minus_words or []) if w and w.strip()))
    if len(minus_words) > 500:
        raise BrowserError("сервис принимает не более 500 уникальных минус-слов")
    if not str(region_id).isdigit() or int(region_id) <= 0:
        raise BrowserError("region_id должен быть положительным числом")
    from playwright.sync_api import sync_playwright
    name = name or f"api-{time.strftime('%Y%m%d-%H%M%S')}"

    with sync_playwright() as pw:
        ctx = _ctx(pw, headless)
        page = ctx.new_page()
        try:
            page.goto(PARSE_URL, wait_until="domcontentloaded")
            time.sleep(3)
            _login_if_needed(page, log)
            if "parseword" not in page.url:
                page.goto(PARSE_URL, wait_until="domcontentloaded")
                time.sleep(3)

            page.fill('textarea[name="core_zapros[]"]', "\n".join(phrases))
            page.fill('input[name="core_name"]', name)
            if minus_words:
                page.fill('textarea[name="core_stoplist_text"]', "\n".join(minus_words))
            # регион: выставляем через select напрямую (быстрые ссылки не для всех гео)
            page.evaluate("""(rid) => {
                const sel = document.querySelector('[name="core_region[]"]');
                if (!sel) return;
                let opt = [...sel.options].find(o => o.value == String(rid));
                if (!opt) { opt = document.createElement('option');
                            opt.value = String(rid); opt.text = String(rid);
                            sel.appendChild(opt); }
                opt.selected = true;
                sel.dispatchEvent(new Event('change', {bubbles: true}));
            }""", str(region_id))
            chosen = page.evaluate("""() => {const s=document.querySelector('[name="core_region[]"]');
                return s ? [...s.selectedOptions].map(o=>o.value+'|'+o.text) : []}""")
            log(f"  маски: {len(phrases)}, минус-слов: {len(minus_words)}, регион: {chosen}")

            page.click("text=Создать задание")
            time.sleep(10)
            log("  задание создано, жду сбора...")

            # ждём готовности: ищем проект по имени в /core
            deadline = time.time() + timeout_min * 60
            core_link = None
            while time.time() < deadline:
                page.goto(CORE_URL, wait_until="domcontentloaded")
                time.sleep(4)
                found = page.evaluate("""(nm) => {
                    for (const tr of document.querySelectorAll('tr')) {
                        if (!tr.innerText.includes(nm)) continue;
                        const a = [...tr.querySelectorAll('a')].map(x=>x.href)
                                    .find(h => /\\/core\\/\\d+/.test(h));
                        return {text: tr.innerText.replace(/\\n/g,' | ').slice(0,180), link: a || null};
                    }
                    return null;
                }""", name)
                if found and found.get("link"):
                    # в таблице статус: ждём, пока перестанет быть «в работе/очередь»
                    if not re.search(r"очеред|работ|парс|%", found["text"], re.I):
                        core_link = found["link"]
                        log(f"  готово: {found['text'][:110]}")
                        break
                    log(f"  ... {found['text'][:90]}")
                time.sleep(20)
            if not core_link:
                raise BrowserError(f"проект «{name}» не собрался за {timeout_min} мин")

            # выгрузка CSV
            page.goto(core_link, wait_until="domcontentloaded")
            time.sleep(5)
            page.click("text=Выгрузка")
            time.sleep(3)
            paths.DATA_ROOT.mkdir(parents=True, exist_ok=True)
            out_csv = paths.DATA_ROOT / f"{name}.csv"
            with page.expect_download(timeout=120000) as dl:
                page.click("text=CSV (win)")
            dl.value.save_as(str(out_csv))
            log(f"  выгрузка: {out_csv}")

            if not keep_project:
                pid = re.search(r"/core/(\d+)", core_link)
                if pid:
                    # прямой вызов, без `import api`: у соседних скиллов бывает
                    # свой модуль с таким же именем и Python подхватит чужой
                    try:
                        import requests
                        requests.post("https://word-keeper.ru/api/remove",
                                      json={"token": paths.token(), "id": pid.group(1)},
                                      timeout=30)
                        log(f"  проект {pid.group(1)} удалён (лимит активных проектов)")
                    except Exception as e:
                        log(f"  проект не удалён: {type(e).__name__}")
            return read_export(out_csv)
        finally:
            ctx.close()


def read_export(path: Path) -> list[dict]:
    """Читает CSV выгрузки Word-Keeper.

    Формат: "Группа | Подгруппа";"Фраза";"Кол-во слов";"Тип";W  (разделитель ;)
    Тип: mine — исходная маска, wordstat — собранная фраза."""
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            text = raw.decode(enc)
            if "Фраза" in text or "фраза" in text.lower():
                break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", "replace")

    rows = []
    for r in csv.reader(text.splitlines(), delimiter=";"):
        if len(r) < 5 or r[1].strip().lower() in ("фраза", ""):
            continue
        try:
            freq = int(str(r[4]).strip() or 0)
        except ValueError:
            freq = None
        rows.append({"phrase": r[1].strip(), "words": r[2].strip(),
                     "kind": r[3].strip(), "freq": freq})
    return rows
