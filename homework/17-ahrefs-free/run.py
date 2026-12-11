# -*- coding: utf-8 -*-
"""ahrefs-free — Domain Rating пачками через бесплатный API Ahrefs.

    python run.py --domains a.ru b.ru
    python run.py --file donors.txt --xlsx
    python run.py --file donors.txt --min-dr 30
    python run.py --sync-top
    python run.py --stats
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime,timezone
import sys
from datetime import date
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC_DIR))

# Консоль Windows живёт в cp1251, и один непредставимый символ роняет весь
# прогон на середине печати — а домены бывают с умляутами и кириллицей
# (IDN). Кодировку консоли не трогаем, чтобы русские подписи оставались
# читаемыми, но запрещаем падать на непечатаемом.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

import cache  # noqa: E402
from client import (ATTRIBUTION, BATCH_SIZE, TOP_FLOOR_DR, TOP_MAX_RANK,  # noqa: E402
                    TOP_PAGE_SIZE, DR_VERSION, AhrefsClient, AhrefsError, normalize_target)
from paths import DR_TTL_DAYS, report_dir, DATA_ROOT  # noqa: E402


def read_targets(args) -> list[str]:
    raw: list[str] = list(args.domains or [])
    for path in args.file or []:
        p = Path(path)
        if not p.exists():
            raise AhrefsError(f"файла нет: {p}")
        if p.suffix.lower() == ".csv":
            with p.open(encoding="utf-8-sig", newline="") as fh:
                for row in csv.reader(fh):
                    if row:
                        raw.append(row[0])
        else:
            raw += p.read_text(encoding="utf-8-sig").splitlines()

    seen, out = set(), []
    for item in raw:
        item = item.strip()
        if not item or item.startswith("#"):
            continue
        dom = normalize_target(item)
        # Пустая строка после нормализации — это мусор вроде "https://"
        # или голого слэша; молча пропускаем, иначе API вернёт 400 и
        # уронит весь прогон из-за одной битой строки в выгрузке.
        if not dom or dom in seen:
            continue
        seen.add(dom)
        out.append(dom)
    return out


def resolve(conn, client, domains: list[str], *, refresh: bool,
            log=print, use_top=False) -> list[dict]:
    """DR для списка. Сеть трогаем только там, где иначе никак.

    Недостающее спрашивается одним POST на каждую тысячу доменов, а не по
    домену за запрос: тысяча доноров укладывается в секунду вместо
    семнадцати минут и в один запрос из минутного лимита вместо всех
    шестидесяти.
    """
    results = []
    to_ask = []
    for dom in domains:
        if not refresh:
            hit = cache.get_fresh(conn, dom)
            if hit is not None:
                checked=conn.execute('SELECT checked_at FROM dr WHERE domain=?',(dom,)).fetchone()['checked_at']
                results.append({'domain':dom,'dr':hit,'source':'кэш','checked_at':checked,'version':DR_VERSION})
                continue
            # Top-domains API does not declare the DR version; no implicit mixing.
            top = cache.get_top(conn, dom) if use_top else None
            if top is not None:
                results.append({"domain": dom, "dr": top[0],
                                "source": f"топ-1М #{top[1]}"})
                continue
        to_ask.append(dom)

    if to_ask:
        batches = (len(to_ask) + BATCH_SIZE - 1) // BATCH_SIZE
        log(f"  спрашиваю Ahrefs: {len(to_ask)} шт. "
            f"({batches} запрос{'' if batches == 1 else 'а'}), "
            f"из кэша {len(results)}")
        answered = client.domain_ratings(to_ask)
        for dom in to_ask:
            dr = answered.get(dom)
            if dr is None:
                # Домен ушёл в запрос, но не вернулся в ответе. Молча
                # проставить ноль нельзя: ноль здесь значит «нет ссылок»,
                # а не «ответа не было».
                log(f"  ! {dom}: Ahrefs не вернул строку")
                results.append({'domain':dom,'dr':None,'source':'нет ответа','checked_at':cache.now_iso(),'version':DR_VERSION})
                continue
            cache.put(conn, dom, dr)
            results.append({'domain':dom,'dr':dr,'source':'API','checked_at':cache.now_iso(),'version':DR_VERSION})

    order = {d: i for i, d in enumerate(domains)}
    results.sort(key=lambda r: order[r["domain"]])
    return results


def sync_top(conn, client, log=print) -> int:
    """Выгружает топ-1М целиком: четыре запроса по 250 000 строк.

    Смысл — не «скачать справочник», а получить оффлайн-ответ на вопрос
    «домен сильнее DR 45?». Слабее в список не попадают вовсе.
    """
    total = 0
    start = 1
    while start <= TOP_MAX_RANK:
        end = min(start + TOP_PAGE_SIZE - 1, TOP_MAX_RANK)
        log(f"  ранги {start}-{end} …")
        rows = client.top_domains(start, end)
        if not rows:
            break
        total += cache.put_top(conn, rows)
        start = end + 1
    cache.set_meta(conn, "top_synced_at", cache.now_iso())
    log(f"  загружено строк: {total}")
    return total


def write_xlsx(rows: list[dict], min_dr: float | None, log=print, output=None) -> Path | None:
    try:
        import openpyxl
    except ImportError:
        log("  ! openpyxl не установлен, xlsx пропущен")
        return None
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "DR"
    ws.append(['домен','DR','источник','прошёл порог','дата измерения UTC','версия DR','ограничение'])
    for r in rows:
        passed = "" if min_dr is None or r["dr"] is None else (
            "да" if r["dr"] >= min_dr else "нет")
        ws.append([r['domain'],r['dr'],r['source'],passed,r.get('checked_at'),r.get('version'),
                   'DR не оценивает URL/качество донора или позицию в Google/Яндексе'])
    ws.freeze_panes = "A2"
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["C"].width = 14
    ws.append([])
    ws.append([ATTRIBUTION])
    if output is None:raise AhrefsError('Explicit new output path required')
    path=Path(output)
    if path.exists():raise AhrefsError('Existing workbook must not be overwritten')
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        wb.save(path)
    except PermissionError:
        log(f"  ! {path.name} занят другим процессом")
        return None
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ahrefs Domain Rating пачками")
    ap.add_argument("--domains", nargs="*", help="домены или URL через пробел")
    ap.add_argument("--file", action="append",
                    help="файл со списком (txt по строке, csv — первая колонка)")
    ap.add_argument("--min-dr", type=float,
                    help="порог: отметить и посчитать прошедших")
    ap.add_argument("--refresh", action="store_true",
                    help="игнорировать кэш и спросить заново")
    ap.add_argument("--sync-top", action="store_true",
                    help=f"выкачать топ-{TOP_MAX_RANK} доменов по DR")
    ap.add_argument("--stats", action="store_true", help="что накоплено")
    ap.add_argument("--xlsx", action="store_true", help="отчёт таблицей")
    ap.add_argument('--execute',action='store_true',help='Явное чтение API с существующим токеном')
    ap.add_argument('--max-requests',type=int,default=2)
    ap.add_argument('--output',help='Новый .xlsx; рядом JSON')
    args = ap.parse_args(argv)
    if args.sync_top:
        raise AhrefsError('Полная синхронизация миллиона доменов пока отложена; сначала живая проверка DR.')
    if args.stats:
        if not (DATA_ROOT/'dr.db').exists():
            print(json.dumps({'database_exists':False,'cached':0}));return 0
    elif not args.execute:
        targets=read_targets(args)
        if not targets:ap.error('Нужен список доменов')
        print(json.dumps({'mode':'local_plan_only','network_requests':0,'targets':targets,
            'version':DR_VERSION,'upper_bound_batch_requests':(len(targets)+BATCH_SIZE-1)//BATCH_SIZE,
            'new_account_or_api_key_created':False},ensure_ascii=False,indent=2));return 0
    else:
        if not args.output or Path(args.output).suffix.lower()!='.xlsx':ap.error('Нужен --output NEW.xlsx')
        if any(p.exists() for p in [Path(args.output),Path(args.output).with_suffix('.json'),
               Path(args.output).with_name(Path(args.output).stem+'_requests.json')]):raise AhrefsError('Output exists')
    conn = cache.connect()

    if args.stats:
        s = cache.stats(conn)
        print(f"кэш DR:        {s['cached']} доменов (свежесть {DR_TTL_DAYS} дн.)")
        print(f"топ-доменов:   {s['top_rows']} строк, "
              f"нижний DR {s['top_min_dr'] or '—'}")
        print(f"выгружен:      {s['top_synced_at'] or 'ни разу'}")
        return 0

    client = AhrefsClient(network_allowed=True,request_budget=args.max_requests,
                          log=lambda message:print(message,file=sys.stderr),
                          checkpoint_path=Path(args.output).with_name(Path(args.output).stem+'_requests.json'))

    if args.sync_top:
        sync_top(conn, client)
        if not (args.domains or args.file):
            return 0

    targets = read_targets(args)
    if not targets:
        ap.error("нечего проверять: задай --domains, --file, --sync-top или --stats")

    rows = resolve(conn, client, targets, refresh=args.refresh,
                   log=lambda message:print(message,file=sys.stderr))

    for r in rows:
        dr = "—" if r["dr"] is None else f"{r['dr']:g}"
        mark = ""
        if args.min_dr is not None and r["dr"] is not None:
            mark = "  +" if r["dr"] >= args.min_dr else "  -"
        print(f"{r['domain']}\t{dr}\t{r['source']}{mark}")

    got = [r for r in rows if r["dr"] is not None]
    print(f"\nвсего {len(rows)}, отвечено {len(got)}", file=sys.stderr)
    if args.min_dr is not None:
        passed = [r for r in got if r["dr"] >= args.min_dr]
        print(f"порог DR>={args.min_dr:g}: прошло {len(passed)}", file=sys.stderr)
    if args.xlsx or args.output:
        path = write_xlsx(rows, args.min_dr, output=args.output)
        if path:
            print(f"таблица: {path}", file=sys.stderr)
    Path(args.output).with_suffix('.json').write_text(json.dumps({'created_at':cache.now_iso(),
        'version':DR_VERSION,'rows':rows,'requests':client.requests,'attribution':ATTRIBUTION,
        'missing_responses':sum(r['dr'] is None for r in rows),'top_cache_used':False},ensure_ascii=False,indent=2),encoding='utf-8')
    conn.close()
    print(ATTRIBUTION, file=sys.stderr)
    return 1 if any(r['dr'] is None for r in rows) else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AhrefsError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nпрервано", file=sys.stderr)
        sys.exit(130)
