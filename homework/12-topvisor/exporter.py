"""
Сохранение результатов в многостраничный Excel + накопление между прогонами
+ оформление широких листов позиций (цвета ТОПов, как в TopVisor).
"""

import pandas as pd
from pathlib import Path
from openpyxl.styles import PatternFill
from openpyxl.utils import get_column_letter

EXCEL_MAX_ROWS = 1_048_575          # лимит Excel минус строка заголовка

# Заливка по бакетам позиций (как в интерфейсе TopVisor)
FILL_TOP3 = PatternFill("solid", fgColor="BDD7EE")    # ТОП-3 — синий
FILL_TOP10 = PatternFill("solid", fgColor="C6EFCE")   # 4-10 — зелёный
FILL_REST = PatternFill("solid", fgColor="E2EFDA")    # ниже ТОП-10 — бледный
FILL_LOST = PatternFill("solid", fgColor="FFC7CE")    # «--» не в ТОПе — розовый


def _set_widths(ws):
    """Читаемые ширины колонок: известные поля — фиксированно,
    остальные (в т.ч. частотности вида «Yandex:213:"!W"») — по заголовку."""
    known = {"keyword": 35, "group": 20, "target_url": 45, "url": 45, "site": 28,
             "region": 18, "date": 12, "alert": 32, "searcher": 10}
    for col in range(1, ws.max_column + 1):
        header = str(ws.cell(row=1, column=col).value or "")
        width = known.get(header, max(12, min(30, len(header) + 4)))
        ws.column_dimensions[get_column_letter(col)].width = width


def _style_summary_sheet(ws):
    """Оформление «Сводки»: колонки ТОПов в цветах бакетов, читаемые ширины."""
    ws.freeze_panes = "A2"
    fills = {"ТОП-1": FILL_TOP3, "ТОП-3": FILL_TOP10, "ТОП-10": FILL_REST}
    widths = {"date": 12, "searcher": 10, "region": 18, "region_index": 8,
              "ключей": 8, "ТОП-1": 12, "ТОП-3": 12, "ТОП-10": 12, "видимость": 14}
    for col in range(1, ws.max_column + 1):
        header = str(ws.cell(row=1, column=col).value)
        ws.column_dimensions[get_column_letter(col)].width = widths.get(header, 12)
        fill = fills.get(header)
        if fill:
            for row in range(2, ws.max_row + 1):
                ws.cell(row=row, column=col).fill = fill


def _style_positions_sheet(ws, vis_by_date):
    """Оформление широкого листа позиций:
    - заливка ячеек по бакету (ТОП-3 / ТОП-10 / ниже / «--»);
    - шапка дат дополняется видимостью («2026-08-04 · 95%»);
    - закрепляются шапка и колонки keyword/url."""
    ws.freeze_panes = "C2"
    ws.column_dimensions["A"].width = 40
    ws.column_dimensions["B"].width = 45
    for col in range(3, ws.max_column + 1):
        ws.column_dimensions[get_column_letter(col)].width = 19   # «2026-08-04 · 73.6%»
        h = ws.cell(row=1, column=col)
        vis = vis_by_date.get(str(h.value))
        if vis is not None:
            h.value = f"{h.value} · {vis}%"
    for row in ws.iter_rows(min_row=2, min_col=3):
        for c in row:
            val = str(c.value or "")
            if not val:
                continue
            if val.startswith("--"):
                c.fill = FILL_LOST
                continue
            try:
                pos = int(val.split()[0])
            except ValueError:
                continue
            c.fill = FILL_TOP3 if pos <= 3 else FILL_TOP10 if pos <= 10 else FILL_REST


def to_excel(data_sheets, output_path, style_positions=None, style_summary=None):
    """
    Сохраняет данные в многостраничный Excel.

    style_positions: {имя_листа: {дата: видимость_%}} — такие листы
    оформляются как широкие таблицы позиций (цвета ТОПов, закреплённые
    колонки). style_summary: {имя_листа} — оформление «Сводки» (колонки
    ТОПов в цветах бакетов). У остальных листов закрепляется шапка.
    Листы длиннее лимита Excel обрезаются (данные отсортированы новыми
    датами вверх, так что режется старый хвост) с предупреждением.

    Args:
        data_sheets: dict {"Лист1": [ {...}, ... ], "Лист2": [ ... ]}
        output_path: путь к файлу
    """
    if Path(output_path).exists():
        raise FileExistsError("Select a new output; accumulation uses --history")
    style_positions = style_positions or {}
    style_summary = style_summary or set()
    try:
        writer = pd.ExcelWriter(output_path, engine="openpyxl")
    except PermissionError:
        raise SystemExit(f"[ERROR] Файл занят (открыт в Excel?) — закрой его и повтори: {output_path}")
    with writer:
        for sheet_name, rows in data_sheets.items():
            if len(rows) > EXCEL_MAX_ROWS:
                print(f"[WARN] Лист «{sheet_name}»: {len(rows)} строк не влезает в Excel — "
                      f"обрезан до {EXCEL_MAX_ROWS} (старые даты отброшены; "
                      f"сузь период или используй --no-competitors)")
                rows = rows[:EXCEL_MAX_ROWS]
            df = pd.DataFrame(rows)
            df.to_excel(writer, sheet_name=sheet_name, index=False)
            ws = writer.sheets[sheet_name]
            if sheet_name in style_positions:
                _style_positions_sheet(ws, style_positions[sheet_name])
            elif sheet_name in style_summary:
                _style_summary_sheet(ws)
            else:
                ws.freeze_panes = "A2"
                _set_widths(ws)


def load_sheet(path, sheet_name):
    """Лист существующего отчёта → список dict. Пусто, если файла/листа нет.

    Нормализует значения после Excel: NaN → None, datetime → ГГГГ-ММ-ДД
    (нужно для честного сравнения ключей при накоплении).
    """
    if not path or not Path(path).exists():
        return []
    # Corrupt or incompatible history must not silently become empty.
    with pd.ExcelFile(path) as workbook:
        if sheet_name not in workbook.sheet_names:
            return []
        df = pd.read_excel(workbook, sheet_name=sheet_name)
    rows = []
    for r in df.to_dict(orient="records"):
        clean = {}
        for k, v in r.items():
            if pd.isna(v):
                v = None
            elif hasattr(v, "strftime"):
                v = v.strftime("%Y-%m-%d")
            clean[str(k)] = v
        rows.append(clean)
    return rows


def merge_rows(old_rows, new_rows, keys):
    """Накопление: объединяет строки по ключу, новые данные поверх старых."""
    merged = {}
    for r in old_rows + new_rows:
        merged[tuple(str(r.get(k)) for k in keys)] = r
    return list(merged.values())
