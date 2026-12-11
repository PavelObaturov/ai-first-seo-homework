"""
Экспорт отчётов текстового анализа в Excel.
"""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

GREEN = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
RED = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
HEAD = Font(bold=True)


def _style_header(ws):
    for cell in ws[1]:
        cell.font = HEAD
    ws.freeze_panes = "A2"


def save_coverage_report(results: list[dict], output_path: Path):
    """Режим phrases: фраза | есть в тексте | частота."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Покрытие"
    ws.append(["Фраза", "Есть в тексте", "Частота"])
    for r in results:
        ws.append([r["keyword"], "Да" if r["found"] else "Нет", r["count"]])
        fill = GREEN if r["found"] else RED
        for cell in ws[ws.max_row]:
            cell.fill = fill
    _style_header(ws)
    ws.column_dimensions["A"].width = 45
    ws.column_dimensions["B"].width = 15
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    print(f"[OK] Отчёт покрытия: {output_path}")


def _write_semantics_sheet(ws, rows, with_position):
    cols = ["Запрос", "Клики", "Показы", "CTR %"] + (["Позиция"] if with_position else [])
    ws.append(cols)
    for r in rows:
        vals = [r["query"], r["clicks"], r["impressions"], r["ctr"]]
        if with_position:
            vals.append(r.get("position", ""))
        ws.append(vals)
    _style_header(ws)
    ws.column_dimensions["A"].width = 50


def save_semantics_report(google_rows, yandex_rows, output_path: Path):
    """Режим semantics: два листа — Яндекс и Google (запросы по URL)."""
    wb = Workbook()
    ws_y = wb.active
    ws_y.title = "Яндекс"
    _write_semantics_sheet(ws_y, yandex_rows, with_position=False)
    ws_g = wb.create_sheet("Google")
    _write_semantics_sheet(ws_g, google_rows, with_position=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    print(f"[OK] Отчёт семантики: {output_path} "
          f"(Яндекс: {len(yandex_rows)}, Google: {len(google_rows)})")


def save_ngram_report(report: dict, output_path: Path):
    """Режим ngrams: фразы и n-граммы — кол-во в тексте + по зонам документа."""
    from ngrams import REPORT_ZONES
    zone_cols = [label for _, label in REPORT_ZONES]

    wb = Workbook()
    ws = wb.active
    ws.title = "Ключевые фразы"
    ws.append(["Фраза", "Лемма", "Кол-во"] + zone_cols + ["Частичных"])
    for r in report["keywords"]:
        ws.append([r["phrase"], r["lemma"], r["count"]]
                  + [r["zones"][z] for z, _ in REPORT_ZONES]
                  + [r.get("partial", 0)])
        # зелёный — точное вхождение; жёлтый — только частичное
        # (перестановка / +-1 слово / вариант написания); красный — ничего
        if r["count"]:
            fill = GREEN
        elif r.get("partial"):
            fill = YELLOW
        else:
            fill = RED
        for cell in ws[ws.max_row][:3]:
            cell.fill = fill
    _style_header(ws)
    ws.column_dimensions["A"].width = 45
    ws.column_dimensions["B"].width = 45

    # n-граммы из ключей — с колонкой «Частичных» и цветовой маркировкой
    for sheet, key in [("Униграммы", "unigrams"), ("Биграммы", "bigrams"),
                       ("Триграммы", "trigrams")]:
        ws = wb.create_sheet(sheet)
        ws.append(["N-gram", "Кол-во"] + zone_cols + ["Частичных"])
        for r in report[key]:
            ws.append([r["ngram"], r["count"]]
                      + [r["zones"][z] for z, _ in REPORT_ZONES]
                      + [r.get("partial", 0)])
            if r["count"]:
                fill = GREEN
            elif r.get("partial"):
                fill = YELLOW
            else:
                fill = RED
            for cell in ws[ws.max_row][:2]:
                cell.fill = fill
        _style_header(ws)
        ws.column_dimensions["A"].width = 45

    # словари страницы — без маркировки (построены из самого текста)
    for sheet, key in [("Словарь униграмм", "dict_unigrams"),
                       ("Словарь биграмм", "dict_bigrams"),
                       ("Словарь триграмм", "dict_trigrams")]:
        ws = wb.create_sheet(sheet)
        ws.append(["N-gram", "Кол-во"] + zone_cols)
        for r in report[key]:
            ws.append([r["ngram"], r["count"]] + [r["zones"][z] for z, _ in REPORT_ZONES])
        _style_header(ws)
        ws.column_dimensions["A"].width = 45

    ws = wb.create_sheet("Сырые данные")
    from openpyxl.styles import Alignment
    raw = report.get("raw", {})
    rows = [("url", report.get("url", ""))] + \
           [(label, raw.get(z, "")) for z, label in REPORT_ZONES]
    for name, value in rows:
        ws.append([name, value])
        ws.cell(row=ws.max_row, column=1).font = HEAD
        ws.cell(row=ws.max_row, column=2).alignment = Alignment(
            wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 150

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    print(f"[OK] N-граммный отчёт: {output_path}")


YELLOW = PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid")
_GAP_FILL = {"нет в тексте": RED, "нет в Title/H1/H2": YELLOW, "ок": GREEN}


def save_gap_report(gap_rows, google_rows, yandex_rows, output_path: Path):
    """Режим gap: лист «Разрыв» + сырая семантика двух источников."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Разрыв"
    ws.append(["Запрос", "Показы Яндекс", "Показы Google", "Позиция Google",
               "Вхождений в тексте", "В Title/H1/H2", "Вердикт"])
    for r in gap_rows:
        ws.append([r["query"], r["imp_y"], r["imp_g"],
                   r["pos_g"] if r["pos_g"] is not None else "",
                   r["in_body"], r["in_strong"], r["verdict"]])
        for cell in ws[ws.max_row]:
            cell.fill = _GAP_FILL[r["verdict"]]
    _style_header(ws)
    ws.column_dimensions["A"].width = 50
    for col in "BCDEFG":
        ws.column_dimensions[col].width = 17

    ws_y = wb.create_sheet("Яндекс")
    _write_semantics_sheet(ws_y, yandex_rows, with_position=False)
    ws_g = wb.create_sheet("Google")
    _write_semantics_sheet(ws_g, google_rows, with_position=True)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    gaps = sum(1 for r in gap_rows if r["verdict"] != "ок")
    print(f"[OK] Отчёт разрыва: {output_path} (проблемных запросов: {gaps} из {len(gap_rows)})")
