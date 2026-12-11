#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Коннектор Yandex Search API (Wordstat) — CLI.

    python run.py check                                  проверить доступ
    python run.py top "пластиковые окна" --region 172    похожие запросы
    python run.py freq "пластиковые окна" --region 172   все операторы разом
    python run.py dynamics "окна" --region 213           динамика по месяцам
    python run.py regions "окна"                         разбивка по регионам
    python run.py tree --out regions.xlsx                справочник регионов
    python run.py expand masks.txt --region 213 --out core.xlsx

Квота — 100 запросов в час на каталог. Одна маска = один запрос.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SKILL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SKILL_DIR))

import api      # noqa: E402
import paths    # noqa: E402


def log(m):
    print(m, flush=True)


def _save_xlsx(rows: list[dict], cols: list[tuple[str, str]], out: Path, title="Wordstat"):
    """rows -> xlsx. cols: [(ключ, заголовок)]."""
    if out.exists(): raise RuntimeError("Output already exists; choose a new filename")
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title[:31]
    for c, (_, head) in enumerate(cols, 1):
        cell = ws.cell(1, c, head)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2B5797")
        cell.alignment = Alignment(horizontal="center")
    for i, r in enumerate(rows, 2):
        for c, (k, _) in enumerate(cols, 1):
            ws.cell(i, c, r.get(k))
    ws.column_dimensions["A"].width = 52
    for c in range(2, len(cols) + 1):
        ws.column_dimensions[chr(64 + c)].width = 16
    ws.freeze_panes = "A2"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    log(f"  файл: {out}")


def cmd_check(_):
    key, folder = paths.key_folder()
    log("  конфигурация присутствует; значения ключа и каталога не выводятся")
    r = api.top_requests("окна", "213", num=1)
    log(f"  ответ получен, total={r['total']} — доступ работает")
    log("  выполнен один проверочный запрос; остаток квоты этим методом не получен")


def cmd_top(args):
    r = api.top_requests(args.phrase, args.region, num=args.num, minus=args.minus or "")
    log(f"  «{args.phrase}» total={r['total']}: похожих {len(r['results'])}, "
        f"ассоциаций {len(r['associations'])}")
    for x in r["results"][:args.show]:
        log(f"    {str(x['phrase'])[:56]:58} {x['count']}")
    if args.out:
        rows = [{**x, "kind": "похожий"} for x in r["results"]]
        rows += [{**x, "kind": "ассоциация"} for x in r["associations"]]
        _save_xlsx(rows, [("phrase", "Фраза"), ("count", "Частота"), ("kind", "Тип")],
                   Path(args.out))


def cmd_freq(args):
    """Все операторы разом — видно, сколько спроса реального, а сколько «широкого»."""
    ops = [("W  (широкая)", api.q_base(args.phrase)),
           ('"W" (фразовая)', api.q_phrase(args.phrase)),
           ('"!W" (точная)', api.q_exact(args.phrase)),
           ('"[!W]" (точная+порядок)', api.q_exact(args.phrase, fixed_order=True))]
    log(f"  «{args.phrase}» регион {args.region or 'все'}:")
    for label, q in ops:
        v = api.top_requests(q, args.region, num=1).get("total")
        log(f"    {label:26} {v}")


def cmd_dynamics(args):
    rows = api.dynamics(args.phrase, args.region, period=args.period, months=args.months, as_of=args.as_of)
    log(f"  «{args.phrase}»: точек {len(rows)}")
    for x in rows[-args.show:]:
        log(f"    {str(x['period']):16} {x['count']}")
    if args.out:
        _save_xlsx(rows, [("period", "Период"), ("count", "Показов")], Path(args.out))


def cmd_regions(args):
    rows = api.regions(args.phrase)
    log(f"  «{args.phrase}»: регионов {len(rows)}")
    for x in rows[:args.show]:
        log(f"    {str(x['name'])[:34]:36} {str(x['count']):>10}  aff={x['affinity']}")
    if args.out:
        _save_xlsx(rows, [("name", "Регион"), ("region_id", "ID"),
                          ("count", "Показов"), ("affinity", "Аффинити")], Path(args.out))


def cmd_tree(args):
    rows = api.regions_flat()
    log(f"  регионов в справочнике: {len(rows)}")
    for x in rows[:args.show]:
        log(f"    {'  ' * x['level']}{x['name']} — {x['id']}")
    if args.out:
        _save_xlsx(rows, [("name", "Регион"), ("id", "ID"), ("level", "Уровень")],
                   Path(args.out))


def cmd_expand(args):
    """Расширение по списку масок из txt. Одна маска = один запрос квоты."""
    masks = read_masks(args.file)
    log(f"  масок: {len(masks)} (квота {api.QUOTA_PER_HOUR}/час)")
    seen, out = set(), []
    for i, m in enumerate(masks, 1):
        try:
            r = api.top_requests(m, args.region, num=args.num, minus=args.minus or "")
        except api.QuotaExceeded as e:
            args.partial=True
            log(f"  ! {e} Собрано по {i-1} маскам из {len(masks)}.")
            break
        except Exception as e:  # noqa: BLE001
            args.partial=True
            log(f"  ! маска «{m}»: {type(e).__name__}; выгрузка частичная")
            break
        add = 0
        for x in r["results"]:
            k = " ".join(str(x["phrase"]).lower().split())
            if k and k not in seen:
                seen.add(k)
                out.append({"phrase": x["phrase"], "count": x["count"], "seed": m})
                add += 1
        log(f"    [{i}/{len(masks)}] {m[:40]:42} +{add} (total={r['total']})")
    log(f"  собрано уникальных: {len(out)}")
    if args.out:
        _save_xlsx(out, [("phrase", "Фраза"), ("count", "Частота"), ("seed", "Маска")],
                   Path(args.out))


def read_masks(path):
    lines=Path(path).read_text(encoding='utf-8-sig').splitlines()
    return list(dict.fromkeys(line.strip() for line in lines if line.strip() and not line.lstrip().startswith('#')))


def build_plan(args):
    requests=[]
    def add(method,body): requests.append({'method':method,'body':body})
    if args.cmd=='check':add('topRequests',api.top_request_body('окна','213',1))
    elif args.cmd=='top':add('topRequests',api.top_request_body(args.phrase,args.region,args.num,args.minus or ''))
    elif args.cmd=='freq':
        for query in [api.q_base(args.phrase),api.q_phrase(args.phrase),api.q_exact(args.phrase),api.q_exact(args.phrase,True)]:
            add('topRequests',api.top_request_body(query,args.region,1))
    elif args.cmd=='dynamics':add('dynamics',api.dynamics_body(args.phrase,args.region,args.period,args.months,args.as_of))
    elif args.cmd=='regions':add('regions',{'phrase':args.phrase});add('getRegionsTree',{})
    elif args.cmd=='tree':add('getRegionsTree',{})
    elif args.cmd=='expand':
        masks=read_masks(args.file)
        if not masks:raise RuntimeError('Mask file is empty')
        for mask in masks:add('topRequests',api.top_request_body(mask,args.region,args.num,args.minus or ''))
    return {'mode':'local_plan_only','network_requests':0,'planned_requests':len(requests),
            'request_bodies':requests,'cost':'Not estimated; current tariff and quota not checked',
            'regions':'explicit all' if getattr(args,'all_regions',False) else getattr(args,'region',None)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Yandex Search API — Wordstat")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="проверить ключ и квоту").set_defaults(func=cmd_check)

    p = sub.add_parser("top", help="похожие запросы и ассоциации")
    p.add_argument("phrase"); p.add_argument("--region"); p.add_argument("--minus")
    p.add_argument("--num", type=int, default=api.MAX_PHRASES)
    p.add_argument("--show", type=int, default=15); p.add_argument("--out")
    p.set_defaults(func=cmd_top)

    p = sub.add_parser("freq", help="частота по всем операторам")
    p.add_argument("phrase"); p.add_argument("--region")
    p.set_defaults(func=cmd_freq)

    p = sub.add_parser("dynamics", help="динамика показов")
    p.add_argument("phrase"); p.add_argument("--region")
    p.add_argument("--period", default="monthly", choices=["daily", "weekly", "monthly"])
    p.add_argument("--show", type=int, default=12); p.add_argument("--out")
    p.set_defaults(func=cmd_dynamics)

    p = sub.add_parser("regions", help="разбивка по регионам")
    p.add_argument("phrase"); p.add_argument("--show", type=int, default=15)
    p.add_argument("--out"); p.set_defaults(func=cmd_regions)

    p = sub.add_parser("tree", help="справочник регионов")
    p.add_argument("--out"); p.add_argument("--show", type=int, default=12)
    p.set_defaults(func=cmd_tree)

    p = sub.add_parser("expand", help="расширение по маскам из txt")
    p.add_argument("file"); p.add_argument("--region"); p.add_argument("--minus")
    p.add_argument("--num", type=int, default=api.MAX_PHRASES)
    p.add_argument("--out"); p.set_defaults(func=cmd_expand)

    for child in sub.choices.values():
        child.add_argument('--execute',action='store_true',help='Реальная API-операция; требует доступа и согласованного расхода')
        child.add_argument('--max-requests',type=int,default=10)
        child.add_argument('--audit',help='Новый JSON с контекстом и сырыми ответами (нужен с --execute)')
    for name in ('top','freq','dynamics','expand'):
        sub.choices[name].add_argument('--all-regions',action='store_true',help='Явно считать по всем регионам')
    sub.choices['dynamics'].add_argument('--months',type=int,default=12)
    sub.choices['dynamics'].add_argument('--as-of',help='Дата отсечения YYYY-MM-DD; default сегодня')
    args = ap.parse_args(argv)
    if args.cmd in ('top','freq','dynamics','expand'):
        if bool(args.region)==bool(args.all_regions):
            ap.error('Укажите --region ID или --all-regions')
    try:
        plan=build_plan(args)
        if not args.execute:
            print(json.dumps(plan,ensure_ascii=False,indent=2));return 0
        if not args.audit:ap.error('С --execute нужен --audit с новым именем JSON')
        audit=Path(args.audit)
        if audit.exists() or (getattr(args,'out',None) and Path(args.out).exists()):
            raise RuntimeError('Output exists; choose a new filename')
        if plan['planned_requests']>args.max_requests:
            raise RuntimeError('Planned requests exceed explicit budget; no request sent')
        paths.key_folder()
        api.configure_network(True,args.max_requests)
    except RuntimeError as error:
        log(str(error));return 1
    result=0
    try:
        args.func(args)
    except api.QuotaExceeded as e:
        log(f"  {e}")
        result=2
    except RuntimeError as e:
        log(f"  {e}")
        result=1
    finally:
        trace=api.request_log()
        failed=any('response' not in item for item in trace)
        if failed or getattr(args,'partial',False):result=result or 1
        audit.parent.mkdir(parents=True,exist_ok=True)
        with audit.open('x',encoding='utf-8') as stream:
            json.dump({'command':args.cmd,'created_at':datetime.now(timezone.utc).isoformat(),
                       'plan':plan,'actual_requests':len(trace),'requests':trace,
                       'complete':result==0,'not_started_requests':max(0,plan['planned_requests']-len(trace))},
                      stream,ensure_ascii=False,indent=2)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
