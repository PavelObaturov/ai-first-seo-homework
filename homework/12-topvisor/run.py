"""
Скилл: Коннектор TopVisor
Точка входа. Только реальный API (только чтение) — ключи в configs/topvisor/.env.

Примеры:
    python run.py --list-projects
    python run.py --domain site.ru
    python run.py --project-id 123456 --region-index 4 --date1 2026-05-01 --date2 2026-08-04
    python run.py --all                # все active-домены из «Паспорт проектов.xlsx»
    python run.py --account-summary   # мини-дашборд по всем проектам аккаунта
"""

import argparse
from copy import copy
import io
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import json
from urllib.parse import urlsplit
import topvisor_client as client

from topvisor_client import (
    get_projects,
    get_competitors,
    get_groups,
    get_keywords,
    get_positions,
    positions_wide,
    summary_from_positions,
)
from exporter import to_excel, load_sheet, merge_rows

BASE = Path(__file__).resolve().parents[2]            # корень проекта
ENV_PATH = BASE / "configs" / "topvisor" / ".env"
PASSPORT_PATH = BASE / "Паспорт проектов.xlsx"
DEFAULT_OUT_DIR = BASE / "data" / "topvisor"
DEFAULT_DAYS = 28                                     # дефолтный период истории

SUMMARY_FIELDS = ("keywords_total", "top3", "top10", "top100", "not_found",
                  "avg_position", "visibility")
STALE_CHECK_DAYS = 7                                  # алерт «съёмов нет N дней»


def load_env(path):
    """Простой парсер .env → dict (без внешних зависимостей).
    utf-8-sig: файл, сохранённый на Windows с BOM, тоже читается корректно."""
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def _hostname(value):
    value = str(value or '').strip().lower()
    parsed = urlsplit(value if '://' in value else '//'+value)
    return (parsed.hostname or '').removeprefix('www.')


def _resolve_project(projects, project_id, domain):
    if project_id:
        rows = [p for p in projects if str(p['project_id']) == str(project_id)]
    else:
        host = _hostname(domain)
        rows = [p for p in projects if host and _hostname(p['site']) == host]
    if len({p['project_id'] for p in rows}) > 1:
        raise SystemExit('[ERROR] Несколько проектов этого домена. Укажите точный --project-id.')
    return rows


def _slug(site):
    """Имя файла из site проекта: demo.ru → demo.ru, мусор → topvisor."""
    s = re.sub(r"^https?://", "", str(site)).strip("/")
    s = re.sub(r"[^\w.-]+", "_", s)
    return s or "topvisor"


def _sheet_name(base, used):
    """Валидное уникальное имя листа Excel (31 символ, без [ ] : * ? / \\)."""
    s = re.sub(r"[\[\]:*?/\\']", "", str(base)).strip()[:31] or "Лист"
    name, i = s, 2
    while name in used:
        suffix = f"_{i}"
        name = s[:31 - len(suffix)] + suffix
        i += 1
    used.add(name)
    return name


def _print_projects(projects):
    print(f"Проектов (строк «ПС × регион»): {len(projects)}")
    print(f"{'project_id':>10}  {'site':<28} {'ПС':<10} {'region_index':>12}  регион")
    for p in projects:
        print(f"{p['project_id']:>10}  {str(p['site']):<28} {str(p['searcher']):<10} "
              f"{str(p['region_index']):>12}  {p['region_name']}")


def _passport_projects(passport_path=PASSPORT_PATH):
    """Активные домены из «Паспорт проектов.xlsx»: [(domain, topvisor_id|None)].

    Колонка topvisor_id необязательна: если её нет — матчим по домену.
    """
    import pandas as pd
    passport_path = Path(passport_path)
    if not passport_path.exists():
        raise SystemExit(f"[ERROR] Не найден паспорт: {passport_path}")
    df = pd.read_excel(passport_path)
    if "active" in df.columns:
        df = df[df["active"].fillna("yes").astype(str).str.lower().str.strip() != "no"]
    out = []
    for _, r in df.iterrows():
        domain = str(r.get("domain", "") or "").strip()
        if not domain or domain.lower() == "nan":
            continue
        tv_id = r.get("topvisor_id") if "topvisor_id" in df.columns else None
        tv_id = None if tv_id is None or str(tv_id).strip() in ("", "-", "—", "nan", "None") \
            else int(float(str(tv_id)))
        out.append((domain, tv_id))
    return out


def _norm_positions(rows):
    """Нормализация истории после чтения из Excel (накопление).
    Строки старого формата (без колонок searcher/region_index) отбрасываются."""
    out, dropped = [], 0
    for r in rows:
        if not r.get("searcher") or r.get("region_index") is None:
            dropped += 1
            continue
        pos = r.get("position")
        out.append({
            "project_id": str(r.get("project_id") or ""),
            "date": str(r.get("date") or "")[:10],
            "searcher": str(r.get("searcher") or ""),
            "region": str(r.get("region") or ""),
            "region_index": int(float(r.get("region_index"))),
            "keyword": str(r.get("keyword") or ""),
            "position": None if pos is None else int(float(pos)),
            "url": str(r.get("url") or ""),
        })
    if dropped:
        print(f"[WARN] {dropped} строк старого формата (без ПС/региона) не перенесены в накопление")
    return [r for r in out if r["date"] and r["keyword"]]


def _norm_competitors(rows):
    """Нормализация листа «Конкуренты» после чтения из Excel."""
    out = []
    for r in rows:
        if not r.get("searcher") or r.get("region_index") is None:
            continue
        pos = r.get("position")
        out.append({
            "project_id": str(r.get("project_id") or ""),
            "date": str(r.get("date") or "")[:10],
            "searcher": str(r.get("searcher") or ""),
            "region": str(r.get("region") or ""),
            "region_index": int(float(r.get("region_index"))),
            "site": str(r.get("site") or ""),
            "keyword": str(r.get("keyword") or ""),
            "position": None if pos is None else int(float(pos)),
            "url": str(r.get("url") or ""),
        })
    return [r for r in out if r["date"] and r["keyword"]]


def _pct(stats_row, key):
    """Доля ключей в ТОПе, % (None — нет данных)."""
    if not stats_row:
        return None
    total = stats_row["keywords_total"] or 0
    return stats_row[key] / total * 100 if total else None


def _trend_cell(cur, prev, decimals=0):
    """Ячейка «41% ▲2»: значение и дельта к предыдущему съёму (в п.п.)."""
    if cur is None:
        return ""
    txt = f"{round(cur, 1):g}%" if decimals else f"{round(cur)}%"
    if prev is None:
        return txt
    d = round(cur - prev, 1)
    if d > 0:
        return f"{txt} ▲{d:g}"
    if d < 0:
        return f"{txt} ▼{-d:g}"
    return txt


def _sort_history(rows):
    """Даты новые сверху, внутри — ПС, регион, ключ по алфавиту."""
    rows.sort(key=lambda r: (r.get("searcher", ""), r.get("region", ""),
                             r.get("site", ""), r["keyword"]))
    rows.sort(key=lambda r: r["date"], reverse=True)
    return rows


def run_project(project_rows, args, api_key, user_id):
    """Полный цикл по одному проекту: все связки «ПС × регион», ключи
    с частотами всех регионов, конкуренты, Excel с накоплением дат."""
    combos = [p for p in project_rows if p["region_index"] is not None]
    if args.region_index is not None:
        combos = [p for p in combos if p["region_index"] == args.region_index]
        if not combos:
            raise SystemExit(f"[ERROR] У проекта нет региона с index={args.region_index} "
                             f"(смотри --list-projects)")
    if not combos:
        raise SystemExit("[ERROR] У проекта нет регионов — добавь ПС/регион в TopVisor")

    project_id, site = combos[0]["project_id"], combos[0]["site"]
    print(f"-> Проект {project_id} ({site}), период {args.date1} — {args.date2}")
    print(f"-> Связок «ПС × регион»: {len(combos)}: "
          + "; ".join(f"{p['searcher']}/{p['region_name']}" for p in combos))

    # 1. Ключи + собранные частотности по всем связкам ПС × регион
    qualifiers = list({(p["searcher"], p["searcher_key"], p["region_key"])
                       for p in combos if p["region_key"] is not None})
    keywords = get_keywords(project_id, api_key, user_id, limit=args.limit,
                            volume_qualifiers=qualifiers)

    # 1b. Названия групп вместо голого group_id
    try:
        groups = get_groups(project_id, api_key, user_id)
    except RuntimeError as e:
        print(f"[WARN] Группы не получены ({e}) — в «Ключах» останется group_id")
        groups = {}
    keywords = [{"keyword": k["keyword"],
                 "group": groups.get(k.get("group_id"), k.get("group_id")),
                 **{c: v for c, v in k.items() if c not in ("keyword", "group_id")}}
                for k in keywords]

    # веса для видимости: частотность W своей связки (Google — "!W"), нет — 1
    def combo_weights(searcher, region_key):
        cols = [f"{searcher}:{region_key}:W", f'{searcher}:{region_key}:"W"',
                f'{searcher}:{region_key}:"!W"']
        if str(searcher).lower() == 'google':
            cols.reverse()
        return {k['keyword']: next((k[c] for c in cols if k.get(c) is not None), 1) for k in keywords}

    weights_map = {(p["searcher"], p["region_index"]): combo_weights(p["searcher"], p["region_key"])
                   for p in combos if p["region_key"] is not None}

    # 2. Конкуренты проекта (позиции придут тем же запросом истории)
    competitors = []
    if args.competitors:
        competitors = get_competitors(project_id, api_key, user_id)
        if competitors:
            print(f"-> Конкурентов в проекте: {len(competitors)}")
    pid_to_site = {str(c["competitor_id"]): c["site"] for c in competitors}

    # 3. История позиций по каждой связке ПС × регион.
    # ВАЖНО: с competitors_ids API возвращает ТОЛЬКО конкурентов (без самого
    # проекта), поэтому свои позиции и конкуренты — двумя отдельными запросами.
    ours_new, comp_new = [], []
    for p in combos:
        tag = {"project_id": str(project_id), "searcher": p["searcher"], "region": p["region_name"],
               "region_index": p["region_index"]}
        own = get_positions(project_id, p["region_index"], args.date1, args.date2,
                            api_key, user_id, keywords_count=len(keywords))
        ours_new += [{"date": r["date"], **tag, "keyword": r["keyword"],
                      "position": r["position"], "url": r["url"]} for r in own]
        n_comp = 0
        if competitors:
            comp = get_positions(project_id, p["region_index"], args.date1, args.date2,
                                 api_key, user_id,
                                 competitors_ids=[c["competitor_id"] for c in competitors],
                                 keywords_count=len(keywords))
            for r in comp:
                if str(r["pid"]) == str(project_id):
                    continue                      # на случай, если API вернёт и наш проект
                comp_new.append({"date": r["date"], **tag,
                                 "site": pid_to_site.get(r["pid"], r["pid"]),
                                 "keyword": r["keyword"],
                                 "position": r["position"], "url": r["url"]})
                n_comp += 1
        print(f"   {p['searcher']}/{p['region_name']} (idx {p['region_index']}): "
              f"строк истории {len(own)}, конкурентов {n_comp}")
    # limit bounds keyword pages upstream, not arbitrary first history rows.

    print(f"-> Ключей в проекте: {len(keywords)}")
    if not ours_new:
        print("[WARN] За период нет съёмов позиций — проверь даты (в TopVisor "
              "позиции появляются после проверки, API сам их не запускает)")

    # An old snapshot can only be reused with an explicit, matching project.
    if args.history:
        old_rows = load_sheet(args.history, 'Позиции по дням')
        if any(str(row.get('project_id')) != str(project_id) for row in old_rows):
            raise SystemExit('[ERROR] История другого проекта или без project_id — не объединена.')

    # 4. Накопление: старые даты из файла + новые поверх
    output_path = Path(args.output) if args.output else DEFAULT_OUT_DIR / f"{_slug(site)}.xlsx"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    merged = merge_rows(_norm_positions(load_sheet(args.history, "Позиции по дням")),
                        ours_new, ("project_id", "date", "searcher", "region_index", "keyword"))
    merged_comp = merge_rows(_norm_competitors(load_sheet(args.history, "Конкуренты")),
                             comp_new, ("project_id", "date", "searcher", "region_index", "site", "keyword"))
    _sort_history(merged)
    _sort_history(merged_comp)

    # 5. Листы: сводка по каждой ПС и широкие «Позиции» — на каждую связку.
    # Сводка — по ВСЕМ датам накопленной истории: строка на дату × регион,
    # проценты ТОП-1/ТОП-3/ТОП-10 со стрелкой к предыдущему съёму.
    hist_combos = sorted({(r["searcher"], r["region"], r["region_index"]) for r in merged})
    summary_by_searcher, vis_maps = {}, {}
    for se, reg, idx in hist_combos:
        subset = [r for r in merged if r["searcher"] == se and r["region_index"] == idx]
        w = weights_map.get((se, idx))
        stats = summary_from_positions(subset, weights=w)          # новые даты первыми
        vis_maps[(se, idx)] = {s["date"]: s["visibility"] for s in stats
                               if s["visibility"] is not None}
        rows_se = summary_by_searcher.setdefault(se, [])
        for i, s in enumerate(stats):
            prev = stats[i + 1] if i + 1 < len(stats) else None
            rows_se.append({
                "date": s["date"], "region": reg, "region_index": idx,
                "ключей": s["keywords_total"],
                "ТОП-1": _trend_cell(_pct(s, "top1"), _pct(prev, "top1")),
                "ТОП-3": _trend_cell(_pct(s, "top3"), _pct(prev, "top3")),
                "ТОП-10": _trend_cell(_pct(s, "top10"), _pct(prev, "top10")),
                "видимость": _trend_cell(s["visibility"],
                                         prev["visibility"] if prev else None, decimals=1),
            })
    for rows_se in summary_by_searcher.values():
        rows_se.sort(key=lambda r: (r["region"], r["region_index"]))
        rows_se.sort(key=lambda r: r["date"], reverse=True)

    # Яндекс первым, остальные ПС по алфавиту
    searchers = sorted(summary_by_searcher, key=lambda s: (s != "Yandex", s))
    sheets = {f"Сводка {se}": summary_by_searcher[se] for se in searchers}
    summary_names = set(sheets)
    used_names = summary_names | {"Позиции по дням", "Конкуренты", "Ключи"}
    style_positions = {}
    for se, reg, idx in hist_combos:
        subset = [r for r in merged if r["searcher"] == se and r["region_index"] == idx]
        name = _sheet_name(f"Позиции {se} {reg}", used_names)
        sheets[name] = positions_wide(subset)
        style_positions[name] = vis_maps.get((se, idx), {})
    sheets["Позиции по дням"] = merged
    if merged_comp:
        sheets["Конкуренты"] = merged_comp
    sheets["Ключи"] = keywords

    sheets['Параметры'] = [
        {'Параметр': 'project_id', 'Значение': str(project_id)},
        {'Параметр': 'Период', 'Значение': args.date1+' — '+args.date2},
        {'Параметр': 'keyword_limit_per_window', 'Значение': args.limit},
        {'Параметр': 'scope', 'Значение': 'Ограниченная выборка ключей; видимость по формуле курса, не интерфейса'},
        {'Параметр': 'history', 'Значение': args.history or ''}]
    raw_path = output_path.with_suffix('.json')
    raw_path.write_text(json.dumps({'project_id': str(project_id), 'reports': sheets,
        'requests': client.request_log(), 'keyword_limit': args.limit,
        'date1': args.date1, 'date2': args.date2, 'limited': True}, ensure_ascii=False, indent=2), encoding='utf-8')
    to_excel(sheets, output_path, style_positions=style_positions,
             style_summary=summary_names)
    dates_total = len({r["date"] for r in merged})
    print(f"[OK] Результат сохранён: {output_path} (дат в накоплении: {dates_total})")


def run_account_summary(projects, args, api_key, user_id):
    """Мини-дашборд по всем проектам аккаунта: строка на проект (первый регион),
    статистика последнего съёма периода. Накопление по датам."""
    first_region = {}
    for p in projects:
        if p["project_id"] not in first_region and p["region_index"] is not None:
            first_region[p["project_id"]] = p

    rows = []
    for p in first_region.values():
        base = {"project_id": p["project_id"], "site": p["site"],
                "searcher": p["searcher"], "region": p["region_name"],
                "region_index": p["region_index"]}
        try:
            raw = get_positions(p["project_id"], p["region_index"],
                                args.date1, args.date2, api_key, user_id)
        except RuntimeError as e:
            print(f"[WARN] {p['site']}: {e}")
            continue
        stats = summary_from_positions(raw)
        if not stats:
            rows.append({"date": "", **base,
                         **{k: None for k in SUMMARY_FIELDS},
                         "days_since_check": None,
                         "alert": f"съёмов нет за весь период ({args.date1} — {args.date2})"})
            print(f"   {p['site']}: съёмов за период нет")
            continue
        latest = stats[0]
        days = (date.today() - date.fromisoformat(latest["date"])).days
        rows.append({"date": latest["date"], **base,
                     **{k: latest[k] for k in SUMMARY_FIELDS},
                     "days_since_check": days,
                     "alert": f"съёмов нет {days} дн." if days > STALE_CHECK_DAYS else ""})
        print(f"   {p['site']}: {latest['date']} — ТОП-10: {latest['top10']}/{latest['keywords_total']}"
              + (f"  [!] съёмов нет {days} дн." if days > STALE_CHECK_DAYS else ""))

    output_path = Path(args.output) if args.output else DEFAULT_OUT_DIR / "account_summary.xlsx"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    merged = merge_rows(load_sheet(output_path, "Проекты"), rows,
                        ("date", "project_id", "region_index"))
    merged.sort(key=lambda r: str(r.get("site") or ""))
    merged.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
    to_excel({"Проекты": merged}, output_path)
    print(f"[OK] Сводка по аккаунту: {output_path} ({len(merged)} строк)")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Коннектор TopVisor: проекты, ключи, позиции")
    parser.add_argument("--project-id", default=None, help="ID проекта в TopVisor")
    parser.add_argument("--domain", default=None,
                        help="Домен — найти проект по site (альтернатива --project-id)")
    parser.add_argument("--region-index", default=None, type=int,
                        help="Только один регион проекта (по умолчанию — все связки ПС × регион)")
    parser.add_argument("--date1",
                        default=(date.today() - timedelta(days=DEFAULT_DAYS - 1)).isoformat(),
                        help=f"Начало периода ГГГГ-ММ-ДД (по умолчанию {DEFAULT_DAYS} дней назад)")
    parser.add_argument("--date2", default=date.today().isoformat(),
                        help="Конец периода ГГГГ-ММ-ДД (по умолчанию сегодня)")
    parser.add_argument("--all", action="store_true",
                        help="Пока отложено: все active-домены из паспорта")
    parser.add_argument("--account-summary", action="store_true",
                        help="Сводка по всем проектам аккаунта")
    parser.add_argument("--list-projects", action="store_true",
                        help="Показать проекты аккаунта (ПС и регионы) и выйти")
    parser.add_argument("--competitors", action=argparse.BooleanOptionalAction, default=False,
                        help="Включить чтение конкурентов проекта (по умолчанию выключено)")
    parser.add_argument("--limit", type=int, default=20,
                        help="Максимум ключей на окно истории (по умолчанию 20; выборка)")
    parser.add_argument("--output", default=None,
                        help="Обязательный новый файл Excel; существующий не перезаписывается")
    parser.add_argument('--history', help='Предыдущий Excel того же project_id; результат всегда новый')
    parser.add_argument('--max-requests', type=int, default=50)
    parser.add_argument('--config', default=str(ENV_PATH),
                        help='Путь к существующему приватному .env TopVisor')
    parser.add_argument('--passport', default=str(PASSPORT_PATH),
                        help='Паспорт проектов для режима --all')
    args = parser.parse_args(argv)
    try:
        d1, d2 = date.fromisoformat(args.date1), date.fromisoformat(args.date2)
    except ValueError:
        parser.error('Неверный формат дат')
    if d2 < d1 or (d2-d1).days >= 90 or d2 > date.today():
        parser.error('Нужен корректный период не длиннее 90 дней без будущих дат')
    client.configure(args.max_requests, args.limit)
    if not args.list_projects:
        if args.all:
            if not args.output or Path(args.output).suffix:
                parser.error('Для --all нужен --output с новой папкой результатов')
        elif not args.output or Path(args.output).suffix.lower() != '.xlsx':
            parser.error('Нужен --output с новым именем .xlsx')
        if not args.all and (Path(args.output).exists() or Path(args.output).with_suffix('.json').exists()):
            raise SystemExit('[ERROR] Результат существует. Укажите новое имя.')
        if args.history and not Path(args.history).is_file():
            raise SystemExit('[ERROR] Файл --history не найден')
        if not (args.project_id or args.domain or args.all or args.account_summary):
            parser.error('Нужен --project-id или --domain')

    config_path = Path(args.config).expanduser().resolve()
    env = load_env(config_path)
    api_key = env.get("TOPVISOR_API_KEY")
    user_id = env.get("TOPVISOR_USER_ID")

    if not api_key or not user_id:
        raise SystemExit(f"[ERROR] Заполни TOPVISOR_API_KEY и TOPVISOR_USER_ID "
                         f"в {config_path} (шаблон: .env.example, инструкция: README.md)")

    print("-> TopVisor")
    projects = get_projects(api_key, user_id)

    if args.list_projects:
        _print_projects(projects)
        return

    if args.account_summary:
        run_account_summary(projects, args, api_key, user_id)
        return

    if args.all:
        passport = _passport_projects(args.passport)
        if not passport:
            raise SystemExit("[ERROR] В паспорте нет активных доменов "
                             "(«Паспорт проектов.xlsx», колонки domain/active)")
        output_dir = Path(args.output).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        for domain, tv_id in passport:
            rows = _resolve_project(projects, tv_id, None if tv_id else domain)
            if not rows:
                print(f"[WARN] {domain}: проекта нет в TopVisor — пропуск")
                continue
            print(f"\n=== {domain} ===")
            try:
                project_args = copy(args)
                project_args.output = str(output_dir / f"{_slug(rows[0]['site'])}.xlsx")
                project_args.history = None
                if Path(project_args.output).exists():
                    print(f"[WARN] {domain}: файл уже существует — пропуск")
                    continue
                run_project(rows, project_args, api_key, user_id)
            except (RuntimeError, SystemExit) as e:
                print(f"[WARN] {domain}: {e}")
        return

    if not args.project_id and not args.domain:
        raise SystemExit("Укажи проект: --project-id 123456 или --domain site.ru "
                         "(посмотреть все: --list-projects; массово: --all)")

    rows = _resolve_project(projects, args.project_id, args.domain)
    if not rows:
        _print_projects(projects)
        raise SystemExit(f"[ERROR] Проект не найден "
                         f"({'id=' + str(args.project_id) if args.project_id else args.domain}) "
                         f"— выбери из списка выше")

    run_project(rows, args, api_key, user_id)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'): stream.reconfigure(encoding='utf-8', errors='replace')
    try:
        main()
    except client.TopvisorError as error:
        print('[ERROR] '+str(error)); sys.exit(1)
