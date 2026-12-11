# -*- coding: utf-8 -*-
"""Сущности темы: топ выдачи → один документ → salience → таблица.

ЗАЧЕМ. Частотный анализ отвечает, какие слова часто встречаются в текстах.
Сущности отвечают на другой вопрос: о чём эти тексты, по мнению самого
Google. Разница видна на синонимах и на понятиях, которых нет в запросе, —
частотный словарь их не покажет, потому что считает только то, что мы уже
знаем.

ПОЧЕМУ ОДИН ДОКУМЕНТ, А НЕ ДЕСЯТЬ. Salience нормализуется по отправленному
документу: оценки из разных документов между собой несравнимы. Склеив топ
в один текст, получаем единую шкалу значимости для всей темы.

ЧТО ИДЁТ В ДОКУМЕНТ. Title, H1, H2 и первые 60 слов каждой страницы —
тема концентрированно, без навигации и подвалов. Полные тексты брать
можно, но тогда один многословный сайт перевесит остальные: salience
считается по документу, и чей текст длиннее, того и сущности.
"""
from __future__ import annotations

import argparse
import json
import hashlib
from analyze_entities_v1 import validate_saved_response
import os
import re
import subprocess
import sys
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlparse

SKILL_ROOT = Path(__file__).resolve().parents[1]
ANALYZER = SKILL_ROOT / "scripts" / "analyze_entities_v1.py"

DEPTH = 10
WORKERS = 6
TIMEOUT = 25

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# Типы, которые к теме отношения не имеют: на коммерческих страницах их
# сотни — цены, телефоны, года, — и они забивают выдачу.
SKIP_TYPES = {"NUMBER", "PRICE", "DATE", "PHONE_NUMBER", "ADDRESS"}

# Кого не разбираем как источник темы. Маркетплейсы и соцсети попадают в
# топ весом домена, а не ответом на запрос, и почти все отдают пустую
# страницу без JavaScript.
STOP_DOMAINS = (
    "ozon.ru", "wildberries.ru", "wb.ru", "vk.com", "vk.ru", "avito.ru",
    "market.yandex.ru", "aliexpress.ru", "dzen.ru", "youtube.com", "ok.ru",
    "pinterest.", "t.me", "yandex.ru", "google.com", "otzovik.com",
    "irecommend.ru", "2gis.ru", "zoon.ru", "prodoctorov.ru",
)

# Регион Яндекса → место Google у каждого поставщика своё
XMLSTOCK_GOOGLE_LR = {213: 1011969, 2: 1012164, 172: 1011776}


# ────────────────────────────── выдача ──────────────────────────────

def _env(names) -> dict:
    """Ключи из окружения, своего .env и конфигов соседей."""
    out = {n: os.environ.get(n, "").strip() for n in names}
    files = [SKILL_ROOT / ".env"]
    configs = SKILL_ROOT.parents[1] / "configs"
    if configs.exists():
        files += [p / ".env" for p in configs.iterdir() if p.is_dir()]
    for f in files:
        if all(out.values()):
            break
        try:
            if not f.exists():
                continue
            for line in f.read_text(encoding="utf-8",
                                    errors="replace").splitlines():
                line = line.strip()
                if "=" not in line or line.startswith("#"):
                    continue
                k, v = line.split("=", 1)
                if k.strip() in out and not out[k.strip()]:
                    out[k.strip()] = v.strip()
        except OSError:
            continue
    return out


def serp_urls(query: str, engine: str = "google", region: int = 213,
              depth: int = DEPTH, log=print) -> list:
    """Live SERP mode deferred: source geography/fallback must first be corrected."""
    raise RuntimeError('Live SERP mode deferred; use --entities-json for saved responses. No paid request sent.')


# ────────────────────────────── тексты ──────────────────────────────

def page_text(url: str) -> str:
    """Тема страницы: заголовки и начало текста."""
    import requests
    from bs4 import BeautifulSoup

    r = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": UA})
    if r.status_code != 200 or not r.text:
        raise RuntimeError(f"HTTP {r.status_code}")

    soup = BeautifulSoup(r.text, "lxml")
    parts = [soup.title.get_text(" ", strip=True) if soup.title else ""]
    for tag in ("h1", "h2"):
        parts += [h.get_text(" ", strip=True) for h in soup.find_all(tag)]

    for junk in soup(["script", "style", "noscript", "nav", "header",
                      "footer", "aside"]):
        junk.decompose()
    body = soup.body or soup
    words = (body.get_text(" ", strip=True) or "").split()
    parts.append(" ".join(words[:60]))
    return " ".join(p for p in parts if p)


def collect_texts(urls: list, log=print) -> dict:
    out: dict = {}
    lock = threading.Lock()

    def one(url: str):
        try:
            text = page_text(url)
        except Exception as e:  # noqa: BLE001
            with lock:
                out[url] = {"error": str(e)[:50]}
            return
        with lock:
            out[url] = {"text": text, "chars": len(text)}

    log(f"  обход: {len(urls)} страниц")
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(one, urls))
    ok = sum(1 for v in out.values() if not v.get("error"))
    log(f"  собрано текстов: {ok} из {len(urls)}")
    return out


# ────────────────────────────── сущности ──────────────────────────────

def analyze(text: str, out_file: Path, log=print) -> dict:
    """Explicit single-document Cloud command is separate from this offline report."""
    raise RuntimeError('Cloud transmission is not part of offline entity reporting')


_MORPH = None


def lemma_key(name: str) -> str:
    """Начальная форма — ключ для схлопывания.

    Google возвращает каждую словоформу отдельной сущностью: «имплант»,
    «импланта», «имплантов», «импланты», «имплантах» — пять строк, и
    salience делится между ними. Для темы это одна сущность, и сумма её
    долей — настоящий вес.
    """
    global _MORPH
    try:
        if _MORPH is None:
            import pymorphy3
            _MORPH = pymorphy3.MorphAnalyzer()
        # Preserve original separators rather than hyphenating every token in a mixed phrase.
        lowered=name.strip().lower()
        return re.sub(r'[0-9a-zа-яё]+',lambda match:_MORPH.parse(match.group(0))[0].normal_form,lowered)
    except ImportError:
        raise RuntimeError('pymorphy3 is required for lemma grouping; no silent lower-case fallback') from None


def merge(data: dict) -> list:
    """Схлопывает сущности по начальной форме.

    Google дробит по двум осям сразу: по типу (одно слово приходит как
    OTHER, CONSUMER_GOOD и WORK_OF_ART) и по падежу. Обе оси для темы
    несущественны — складываем.
    """
    validate_saved_response(data)
    by_name: dict = defaultdict(lambda: {
        "salience": 0.0, "mentions": 0, "types": defaultdict(int),
        "meta": {}, "forms": set()})

    for e in data.get("entities") or []:
        if e["type"] in SKIP_TYPES:
            continue
        raw = e["name"].strip()
        if len(raw) < 3:
            continue
        key = lemma_key(raw)
        row = by_name[key]
        row["salience"] += e["salience"]
        row["mentions"] += len(e["mentions"])
        row["types"][e["type"]] += 1
        row["forms"].add(raw.lower())
        if e.get("metadata") and not row["meta"]:
            row["meta"] = e["metadata"]

    out = []
    for key, row in by_name.items():
        types = sorted(row["types"].items(), key=lambda kv: -kv[1])
        out.append({
            "entity": key.lower(),
            "type": types[0][0] if types else "",
            "salience": row["salience"],
            "mentions": row["mentions"],
            "forms": len(row["forms"]),
            "kg": row["meta"].get("wikipedia_url", ""),
        })
    out.sort(key=lambda r: -r["salience"])
    return out


# ────────────────────────────── выгрузка ──────────────────────────────

METHOD = [
    ('ЛОКАЛЬНАЯ ОБРАБОТКА СОХРАНЁННОГО ОТВЕТА',''),
    ('Происхождение','Точный файл и SHA-256 записаны в Контексте; новый запрос в Google/SERP не выполнялся.'),
    ('Salience','Исходная оценка v1 в диапазоне0..1 для одного отправленного документа. Это не частота запросов и не ранжирование.'),
    ('Сумма','Фактическая сумма исходных оценок сохранена отдельно; равенство1 не предполагается.'),
    ('Схлопывание','Авторская группировка по лемме с суммой salience и mentions; тип выбирается по числу исходных строк. Семантические омонимы автоматически не разрешаются.'),
    ('Доля, %','Повторная нормировка только оставшихся/объединённых строк, другой знаменатель относительно исходного API. Не исходная вероятность API.'),
    ('Фильтр автора','NUMBER, PRICE, DATE, PHONE_NUMBER, ADDRESS и имена короче3 исключены из производной таблицы; сырой JSON сохраняется целиком.'),
    ('Формы','Число разных написаний, не доказательство полноты раскрытия темы.'),
    ('Предел','Не норматив текста для Google/Яндекса/Алисы. Новый SEO-аудит или эффект на наших сайтах здесь не измерен.'),
]


def to_excel(query: str, engine: str, rows: list, sources: dict,
             out_dir: Path, log=print, context=None) -> Path:
    from openpyxl import Workbook
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    head_fill = PatternFill("solid", fgColor="1F3864")
    head_font = Font(bold=True, color="FFFFFF", size=10)
    total = sum(r["salience"] for r in rows) or 1

    ws = wb.active
    ws.title = "Сущности"
    cols = [("Фраза", 26), ("Сущность", 30), ("Тип", 15), ("Salience", 10),
            ("Доля, %", 9), ("Упоминаний", 12), ("Форм", 7),
            ("Knowledge Graph", 46)]
    for i, (name, width) in enumerate(cols, start=1):
        c = ws.cell(row=1, column=i, value=name)
        c.fill, c.font = head_fill, head_font
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = width
    for i, r in enumerate(rows, start=2):
        for col, value in enumerate(
                [query, r["entity"], r["type"], r["salience"],
                 round(100 * r["salience"] / total, 2), r["mentions"],
                 r["forms"], r["kg"]], start=1):
            ws.cell(row=i, column=col, value=value)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:H{len(rows) + 1}"
    if rows:
        ws.conditional_formatting.add(
            f"D2:D{len(rows) + 1}",
            ColorScaleRule(start_type="min", start_color="FFFFFF",
                           end_type="max", end_color="63BE7B"))

    ws2 = wb.create_sheet("Источники")
    for i, (name, width) in enumerate(
            [("№", 5), ("Домен", 28), ("Адрес", 70), ("Символов", 11),
             ("Статус", 22)], start=1):
        c = ws2.cell(row=1, column=i, value=name)
        c.fill, c.font = head_fill, head_font
        ws2.column_dimensions[get_column_letter(i)].width = width
    for i, (url, row) in enumerate(sources.items(), start=2):
        ws2.cell(row=i, column=1, value=i - 1)
        ws2.cell(row=i, column=2,
                 value=urlparse(url).netloc.replace("www.", ""))
        ws2.cell(row=i, column=3, value=url)
        ws2.cell(row=i, column=4, value=row.get("chars"))
        ws2.cell(row=i, column=5,
                 value=row.get("error") or "в документе")
    ws2.freeze_panes = "A2"

    ws3 = wb.create_sheet("Методика")
    ws3.column_dimensions["A"].width = 30
    ws3.column_dimensions["B"].width = 118
    for i, (left, right) in enumerate(METHOD, start=1):
        a = ws3.cell(row=i, column=1, value=left)
        b = ws3.cell(row=i, column=2, value=right)
        b.alignment = Alignment(wrap_text=True, vertical="top")
        if not right:
            for col in (1, 2):
                cc = ws3.cell(row=i, column=col)
                cc.fill, cc.font = head_fill, head_font
            ws3.row_dimensions[i].height = 20
        else:
            a.font = Font(bold=True, size=10)
            a.alignment = Alignment(wrap_text=True, vertical="top")
            ws3.row_dimensions[i].height = max(16, 13 * (len(right) // 105 + 1))

    f=Path(out_dir)
    if f.suffix.lower()!='.xlsx':raise ValueError('Нужен явный новый .xlsx')
    if f.exists():raise ValueError('Файл существует; выберите новое имя')
    ws4=wb.create_sheet('Контекст')
    ws4.append(['Параметр','Значение'])
    for key,value in (context or {}).items():ws4.append([key,json.dumps(value,ensure_ascii=False) if isinstance(value,(dict,list)) else value])
    ws4.freeze_panes='A2';ws4.column_dimensions['A'].width=35;ws4.column_dimensions['B'].width=100
    f.parent.mkdir(parents=True,exist_ok=True);wb.save(f)
    log(f"  файл: {f}")
    return f


def main(argv=None) -> int:
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    ap=argparse.ArgumentParser(description='Локальная обработка сохранённых сущностей v1; без SERP/Cloud')
    ap.add_argument('query',nargs='?',default='Сохранённый ответ v1')
    ap.add_argument('--entities-json',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True,help='Новый файл .xlsx')
    args=ap.parse_args(argv)
    if args.out.exists() or args.out.with_suffix('.json').exists():raise ValueError('Output существует')
    raw=args.entities_json.read_bytes();data=validate_saved_response(json.loads(raw.decode('utf-8-sig')))
    rows=merge(data)
    context={'mode':'offline_saved_response','source_file':str(args.entities_json.resolve()),
             'source_sha256':hashlib.sha256(raw).hexdigest(),'new_network_requests':0,
             'original_entities':len(data['entities']),'merged_entities':len(rows),
             'original_salience_sum':sum(e['salience'] for e in data['entities']),
             'merged_salience_sum':sum(e['salience'] for e in rows),
             'input_text_provenance':'Not inferred from entity names; see source response'}
    to_excel(args.query,'saved_response',rows,{},args.out,context=context)
    with args.out.with_suffix('.json').open('x',encoding='utf-8') as stream:
        json.dump({'context':context,'source_response':data,'merged':rows},stream,ensure_ascii=False,indent=2)
    print(json.dumps(context,ensure_ascii=False));return 0


if __name__ == "__main__":
    try:raise SystemExit(main())
    except (RuntimeError,ValueError,OSError) as error:
        print(f'Ошибка: {error}',file=sys.stderr);raise SystemExit(1)
