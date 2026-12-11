#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Коннектор Word-Keeper: парсинг фраз из Wordstat + съём частотностей.

Команды:
    balance                       — лимиты и рубли на счету
    projects [--clean]            — проекты аккаунта (лимит 15), --clean удалить [API]-проекты
    freq --file phrases.txt --geo 213 [--kind exact|phrase|base] [--fixed-order]
                                  — массовый съём частот (API, батчи по 1000)
    parse --phrase "..." | --file masks.txt --geo 172 [--minus stop.txt] [--no-headless]
                                  — расширение через кабинет (до 2000 фраз на маску)
    full  --phrase "..." --geo 172 [--minus stop.txt]
                                  — парсинг + сразу частоты "!W" по собранным фразам

Результат: data/wordkeeper/<имя>.xlsx (+ сырой CSV выгрузки).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SKILL_DIR))

import paths     # noqa: E402
import api       # noqa: E402
import browser   # noqa: E402

import openpyxl                                     # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402

HDR_FONT = Font(bold=True, color="FFFFFF")
HDR_FILL = PatternFill("solid", fgColor="2B5797")
CENTER = Alignment(horizontal="center", vertical="center")


def log(msg):
    print(msg, flush=True)


def read_lines(path: str) -> list[str]:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return [l.strip() for l in raw.decode(enc).splitlines() if l.strip()]
        except UnicodeDecodeError:
            continue
    return []


def save_xlsx(rows: list[dict], out: Path, freq_col: str = "Точная \"!W\""):
    if out.exists():
        raise FileExistsError(f"Файл уже существует: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Фразы"
    cols = ["Фраза", "Слов", "Источник", "Базовая W", freq_col]
    for c, h in enumerate(cols, 1):
        cell = ws.cell(1, c, h)
        cell.font, cell.fill = HDR_FONT, HDR_FILL
        cell.alignment = CENTER
    for i, r in enumerate(rows, 2):
        ws.cell(i, 1, r.get("phrase"))
        ws.cell(i, 2, r.get("words")).alignment = CENTER
        ws.cell(i, 3, r.get("kind")).alignment = CENTER
        ws.cell(i, 4, r.get("freq")).alignment = CENTER
        ws.cell(i, 5, r.get("exact")).alignment = CENTER
    ws.column_dimensions["A"].width = 55
    for col in "BCDE":
        ws.column_dimensions[col].width = 14
    ws.freeze_panes = "A2"
    try:
        wb.save(out)
    except PermissionError:
        raise SystemExit(f"Файл занят (открыт в Excel?): {out}")
    return out


def cmd_balance(_):
    b = api.balance()
    log(f"Лимиты: {b['limit']}  |  Рубли: {b['rub']}")
    return 0


def cmd_projects(args):
    cores = api.all_cores()
    log(f"Проектов в аккаунте: {len(cores)} (лимит {api.MAX_PROJECTS})")
    for pid, nm in list(cores.items())[:40]:
        log(f"  {pid}  {nm}")
    if args.clean:
        killed = 0
        for pid, nm in cores.items():
            if "[API]" in str(nm) or str(nm).startswith(("freq-", "api-", "TEST ")):
                api.remove(pid)
                killed += 1
                time.sleep(1)
        log(f"Удалено служебных проектов: {killed}")
    return 0


def cmd_freq(args):
    phrases = read_lines(args.file) if args.file else [args.phrase]
    freqs = api.frequencies(phrases, args.geo, kind=args.kind,
                            fixed_order=args.fixed_order, log=log)
    rows = [{"phrase": p, "exact": freqs.get(p)} for p in phrases]
    out = paths.DATA_ROOT / f"freq_{args.kind}_{args.geo}_{time.strftime('%Y-%m-%d')}.xlsx"
    save_xlsx(rows, out, freq_col=f"Частота ({args.kind})")
    got = sum(1 for r in rows if r["exact"] is not None)
    log(f"Готово: {got}/{len(rows)} частот  →  {out}")
    return 0


def cmd_parse(args):
    masks = read_lines(args.file) if args.file else [args.phrase]
    minus = read_lines(args.minus) if args.minus else []
    rows = browser.parse_phrases(masks, args.geo, minus_words=minus,
                                 name=args.name, keep_project=args.keep,
                                 headless=not args.no_headless, log=log)
    out = paths.DATA_ROOT / f"parse_{args.geo}_{time.strftime('%Y-%m-%d_%H%M')}.xlsx"
    save_xlsx(rows, out)
    log(f"Собрано фраз: {len(rows)}  →  {out}")
    return 0


def cmd_full(args):
    masks = read_lines(args.file) if args.file else [args.phrase]
    minus = read_lines(args.minus) if args.minus else []
    log("ЭТАП 1: парсинг Wordstat через кабинет")
    rows = browser.parse_phrases(masks, args.geo, minus_words=minus,
                                 name=args.name, keep_project=args.keep,
                                 headless=not args.no_headless, log=log)
    log(f"  собрано фраз: {len(rows)}")
    if not rows:
        return 1
    log("\nЭТАП 2: точная частота \"!W\" по собранным фразам (API)")
    freqs = api.frequencies([r["phrase"] for r in rows], args.geo,
                            kind="exact", fixed_order=args.fixed_order, log=log)
    for r in rows:
        r["exact"] = freqs.get(r["phrase"])
    rows.sort(key=lambda r: -(r.get("exact") or 0))
    out = paths.DATA_ROOT / f"full_{args.geo}_{time.strftime('%Y-%m-%d_%H%M')}.xlsx"
    save_xlsx(rows, out)
    got = sum(1 for r in rows if r.get("exact") is not None)
    top = rows[:5]
    log(f"\nГотово: {len(rows)} фраз, точная частота у {got}")
    log("Топ: " + ", ".join(f"{r['phrase']}={r.get('exact')}" for r in top))
    log(f"Файл: {out}")
    return 0


def local_plan(args) -> dict:
    """Показывает границы будущего сетевого запуска, не читая секреты."""
    plan = {"mode": "plan", "network_requests": 0, "command": args.cmd}
    if args.cmd in ("freq", "parse", "full"):
        phrases = read_lines(args.file) if args.file else [args.phrase]
        plan.update(phrases=len(phrases), geo=str(args.geo))
    if args.cmd == "freq":
        plan.update(kind=args.kind, fixed_order=bool(args.fixed_order), batches=(len(phrases) + 999) // 1000)
    if args.cmd in ("parse", "full"):
        minus = read_lines(args.minus) if args.minus else []
        plan.update(minus_words=len(minus), keep_project=bool(args.keep), headless=not args.no_headless)
    if args.cmd == "projects":
        plan["clean"] = bool(args.clean)
    return plan


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Коннектор Word-Keeper")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("balance"); p.add_argument("--execute", action="store_true")
    p.set_defaults(func=cmd_balance)

    p = sub.add_parser("projects"); p.add_argument("--clean", action="store_true")
    p.add_argument("--execute", action="store_true")
    p.set_defaults(func=cmd_projects)

    p = sub.add_parser("freq")
    p.add_argument("--file"); p.add_argument("--phrase")
    p.add_argument("--geo", required=True)
    p.add_argument("--kind", default="exact", choices=["exact", "phrase", "base"])
    p.add_argument("--fixed-order", action="store_true")
    p.add_argument("--execute", action="store_true")
    p.set_defaults(func=cmd_freq)

    for nm, fn in (("parse", cmd_parse), ("full", cmd_full)):
        p = sub.add_parser(nm)
        p.add_argument("--file"); p.add_argument("--phrase")
        p.add_argument("--geo", required=True)
        p.add_argument("--minus"); p.add_argument("--name")
        p.add_argument("--keep", action="store_true", help="не удалять проект в кабинете")
        p.add_argument("--no-headless", action="store_true", help="показать браузер")
        p.add_argument("--fixed-order", action="store_true")
        p.add_argument("--execute", action="store_true")
        p.set_defaults(func=fn)

    args = ap.parse_args()
    if getattr(args, "file", None) is None and getattr(args, "phrase", None) is None \
            and args.cmd in ("freq", "parse", "full"):
        ap.error("нужен --phrase или --file")
    if not args.execute:
        print(json.dumps(local_plan(args), ensure_ascii=False, indent=2))
        return 0
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
