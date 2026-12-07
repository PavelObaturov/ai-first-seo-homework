"""Сборка нескольких отчётов Keys.so в одну xlsx-книгу (лист на отчёт).

Колонки переименовываются под интерфейс Keys.so (fields.ru_columns),
шапка закрепляется, включается автофильтр, ширина колонок подгоняется.
"""

import sys
from pathlib import Path

import pandas as pd
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fields import ru_columns

MAX_COL_WIDTH = 60
SHEET_LIMIT = 31  # ограничение Excel на длину имени листа


def _autoformat(ws, df) -> None:
    """Ширина колонок по содержимому (сэмпл), закрепление шапки, автофильтр."""
    if df.empty:
        return
    sample = df.head(200)
    for i, col in enumerate(df.columns, start=1):
        header = len(str(col))
        body = int(sample[col].astype(str).str.len().max() or 0)
        width = min(max(header, body) + 2, MAX_COL_WIDTH)
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def write_workbook(path: Path, sheets: list[tuple[str, str, list[dict]]],
                   index_rows: list[dict] | None = None) -> None:
    """sheets: список (имя_листа, тип_отчёта, строки). index_rows — лист «Обзор»."""
    path.parent.mkdir(parents=True, exist_ok=True)
    used: set[str] = set()
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        if index_rows:
            idx = pd.DataFrame(index_rows)
            idx.to_excel(xw, sheet_name="Обзор", index=False)
            _autoformat(xw.sheets["Обзор"], idx)
        for name, report, rows in sheets:
            df = pd.json_normalize(rows)
            df = df.rename(columns=ru_columns(report, df.columns))
            name = name[:SHEET_LIMIT]
            n = name
            k = 2
            while n in used:  # уникальность имён листов
                n = f"{name[:SHEET_LIMIT - 2]}~{k}"
                k += 1
            used.add(n)
            df.to_excel(xw, sheet_name=n, index=False)
            _autoformat(xw.sheets[n], df)
