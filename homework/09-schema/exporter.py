"""
Отчёт по Schema.org в Excel — 3 листа:
  - Разметка: объекты, свёрнутые по (url, тип, статус, нехватка) с колонкой «Кол-во»
    (одинаковые ListItem/Product из карусели не раздувают отчёт на тысячи строк);
  - Проблемы: только объекты без обязательных полей, сгруппированы — что чинить;
  - Сводка: покрытие, готовность к rich, топ типов.
Цвет строки по статусу.
"""
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import PatternFill, Font

GREEN = PatternFill("solid", fgColor="C6EFCE")
YELLOW = PatternFill("solid", fgColor="FFEB9C")
RED = PatternFill("solid", fgColor="FFC7CE")
GREY = PatternFill("solid", fgColor="E7E6E6")
HEAD = Font(bold=True)

# ключ свёртки: одинаковые объекты одной страницы схлопываются в одну строку
_COLLAPSE = ("url", "type", "all_types", "status", "rich_result",
             "required_missing", "recommended_coverage", "recommended_missing",
             "unknown_types", "unknown_props", "note")

COLUMNS = [
    ("url", "URL"), ("type", "Тип"), ("count", "Кол-во"), ("status", "Статус"),
    ("rich_result", "Rich-флаг справочника"), ("required_missing", "Нет полей по справочнику"),
    ("recommended_coverage", "Рекоменд."), ("recommended_missing", "Нет рекоменд."),
    ("all_types", "Все @type"), ("unknown_types", "Неизв. тип"),
    ("unknown_props", "Неизв. свойства"), ("note", "Примечание"),
]


def _fill(r):
    st = r.get("status", "")
    if st in ("Нет обязательных", "Нет разметки", "Не загрузилось", "Тип не из schema.org"):
        return RED
    if r.get("recommended_missing"):
        return YELLOW
    if st.startswith("OK") or st.startswith("Валиден"):
        return GREEN
    return GREY


def _collapse(results):
    """Схлопывает одинаковые объекты страницы, добавляя count."""
    buckets = defaultdict(int)
    sample = {}
    for r in results:
        key = tuple(str(r.get(k, "")) for k in _COLLAPSE)
        buckets[key] += 1
        sample.setdefault(key, r)
    out = []
    for key, n in buckets.items():
        row = dict(sample[key])
        row["count"] = n
        out.append(row)
    out.sort(key=lambda r: (r["url"], -r["count"]))
    return out


def _cell(v):
    if isinstance(v, bool):
        return "Да" if v else ""
    return v if v not in (None, "") else "—"


def save_schema_report(results, output_path: Path):
    wb = Workbook()

    # --- Лист 1: Разметка (свёрнутая) ---
    ws = wb.active
    ws.title = "Разметка"
    ws.append([c[1] for c in COLUMNS])
    for cell in ws[1]:
        cell.font = HEAD
    for r in _collapse(results):
        ws.append([_cell(r.get(k)) for k, _ in COLUMNS])
        for cell in ws[ws.max_row]:
            cell.fill = _fill(r)
    ws.freeze_panes = "A2"
    for col, w in (("A", 46), ("B", 22), ("C", 8), ("D", 20), ("F", 20)):
        ws.column_dimensions[col].width = w

    ws.column_dimensions['E'].width = 25
    ws.column_dimensions['F'].width = 30

    # --- Лист 2: Проблемы (нет обязательных полей) ---
    pr = wb.create_sheet("Проблемы")
    pr.append(["Тип", "Нет поля", "Объектов", "Страниц", "Примеры страниц"])
    for cell in pr[1]:
        cell.font = HEAD
    problems = defaultdict(lambda: {"n": 0, "urls": set()})
    for r in results:
        if r.get("status") == "Нет обязательных":
            k = (r["type"], r.get("required_missing", ""))
            problems[k]["n"] += 1
            problems[k]["urls"].add(r["url"])
    for (typ, field), v in sorted(problems.items(), key=lambda x: -x[1]["n"]):
        ex = ", ".join(sorted(v["urls"])[:3])
        pr.append([typ, field, v["n"], len(v["urls"]), ex])
        for cell in pr[pr.max_row]:
            cell.fill = RED
    if pr.max_row == 1:
        pr.append(["Нет пропусков полей по локальной КБ в распознанных объектах", "", "", "", ""])
    for col, w in (("A", 24), ("B", 22), ("C", 10), ("D", 9), ("E", 60)):
        pr.column_dimensions[col].width = w

    # --- Лист 3: Сводка ---
    sm = wb.create_sheet("Сводка")
    sm.append(["Показатель", "Значение"])
    sm["A1"].font = sm["B1"].font = HEAD
    urls = {r["url"] for r in results}
    with_schema = {r["url"] for r in results if r["type"] != "—"}
    objs = [r for r in results if r["type"] != "—"]
    rich_ok = sum(1 for r in objs if r.get("rich_result") and r.get('valid') and not r.get("required_missing"))
    unknown_urls = {r['url'] for r in results if r['status'] in ('Не загрузилось','Нет сохранённого HTML','Ошибка JSON-LD','HTTP неуспешен')}
    without_schema = {r['url'] for r in results if r['status'] == 'Нет разметки'}
    no_req = sum(1 for r in objs if r.get("status") == "Нет обязательных")
    for label, val in [
        ("URL в исходном списке", len(urls)),
        ("Со разметкой", len(with_schema)),
        ("Без найденной разметки", len(without_schema)),
        ("С ошибкой/не проверены полностью", len(unknown_urls)),
        ("Объектов разметки всего", len(objs)),
        ("Уникальных типов", len({r["type"] for r in objs})),
        ("Прошли проверку полей rich-КБ", rich_ok),
        ("С нехваткой обязательных полей", no_req),
    ]:
        sm.append([label, val])
    sm.append([])
    sm.append(["Топ типов разметки", ""])
    sm[sm.max_row][0].font = HEAD
    for t, n in Counter(r["type"] for r in objs).most_common(15):
        sm.append([t, n])
    sm.append(['Основание','Справочник автора 2026-07; актуальность Google/Яндекса и показ сниппета не подтверждены'])
    for col, w in (("A", 40), ("B", 50)):
        sm.column_dimensions[col].width = w

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    print(f"[OK] Отчёт сохранён: {output_path}")
