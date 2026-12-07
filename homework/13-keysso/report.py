"""Отчёты Keys.so: органика и ссылки домена. Выгрузка в xlsx + json.

Примеры:
    python report.py organic-keywords --domain example.ru --base msk
    python report.py organic-competitors --domain example.ru --max-rows 200
    python report.py links-domains --domain example.ru --filter "dr>30"
    python report.py bundle --domain example.ru --max-rows 500   # все отчёты в одну книгу
    python report.py limits

Результат: data/keysso/<домен>/<отчёт>_<база>_<дата>.xlsx и .json
Для bundle — одна книга data/keysso/<домен>/<домен>_<база>_<дата>.xlsx (лист на отчёт).
"""

import argparse
import io
import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

# На Windows консоль по умолчанию cp1252 — ломает кириллицу и «→». Переключаем на UTF-8.
if sys.platform == "win32" and hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from classify import classify_url
from client import BASES, KeysoClient
from fields import ru_columns
from workbook import write_workbook

_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = _ROOT / "data" / "keysso"
# учебная раскладка (configs/) и прод-раскладка (config/) — берём первый существующий
_STOP_CANDIDATES = (_ROOT / "configs" / "keysso" / "stoplist.txt",
                    _ROOT / "config" / "keysso" / "stoplist.txt")
STOPLIST = next((p for p in _STOP_CANDIDATES if p.exists()), _STOP_CANDIDATES[0])


def slug(s: str) -> str:
    """Имя папки-проекта: у домена сохраняем точки (example.ru), у фразы пробелы → дефис."""
    return re.sub(r"[^\w.]+", "-", s.strip().lower()).strip("-.")[:60] or "_"


def subject_dir(subject: str) -> Path:
    """Папка-проект data/keysso/<домен|фраза>/ (итоговый — в корне, сырьё — в raw/)."""
    return DATA_DIR / slug(subject)

# report -> (путь API, есть ли параметр base, сортировка по умолчанию, описание)
REPORTS = {
    "organic-keywords": ("/report/simple/organic/keywords", True, "wsk|desc",
                         "Ключевые фразы домена в органике (word, url, ws, wsk, pos, kei...)"),
    "organic-pages": ("/report/simple/organic/sitepages", True, "it10|desc",
                      "Страницы домена в выдаче (url, it1..it50, vis)"),
    "organic-pages-with-keys": ("/report/simple/organic/sitepages/withkeys", True, "it10|desc",
                                "Страницы домена + ключи по каждой"),
    "organic-competitors": ("/report/simple/organic/concurents", True, "cnt|desc",
                            "Конкуренты в органике (name, perc, theme, cnt, vis)"),
    "organic-lost": ("/report/simple/organic/lost_keywords", True, "wsk|desc",
                     "Упущенные ключевые фразы домена"),
    "links-backlinks": ("/report/simple/links/backlinks", False, "created_at|desc",
                        "Входящие ссылки (anchor, source_url, url, source_dr, status)"),
    "links-domains": ("/report/simple/links/backlinks-domains", False, "dr|desc",
                      "Ссылающиеся домены (name, dr, outlinks_count, ips, vis)"),
    "links-anchors": ("/report/simple/links/backlinks-anchor", False, "backlinks_count|desc",
                      "Анкор-лист входящих ссылок"),
    "links-ip": ("/report/simple/links/backlinks-ip", False, None,
                 "Ссылающиеся IP-адреса"),
    "links-outlinks": ("/report/simple/links/outlinks", False, None,
                       "Исходящие ссылки домена"),
    "links-outlinks-domains": ("/report/simple/links/outlinks-domains", False, "dr|desc",
                               "Домены, на которые ссылается сайт"),
    "links-pages": ("/report/simple/links/pages", False, None,
                    "Страницы домена с входящими ссылками"),
}

# Групповой отчёт по доменам: лист -> (шаблон пути с {rid}, тип для fields, сортировка, описание)
GROUP_REPORTS = {
    "Домены": ("/report/group/domains/{rid}", "group-domains", "it10|desc",
               "Домены группы с метриками (топ1-50, трафик, контекст)"),
    "Ядро группы": ("/report/group/organic/keywords/{rid}", "group-keywords", "wsk|desc",
                    "Объединённое ядро: ключи всех доменов группы (ws, wsk, конкурентов в топ-50)"),
    "Конкуренты": ("/report/group/organic/concurents/{rid}", "group-concurents", "cnt|desc",
                   "Общие конкуренты группы (похожесть %, общих ключей в топ-50)"),
    "Страницы": ("/report/group/organic/sitepages/{rid}", "group-sitepages", "it10|desc",
                 "Страницы доменов группы в выдаче (топ1-50, видимость)"),
}

# Короткие имена листов для bundle (лимит Excel — 31 символ)
SHEET_NAMES = {
    "organic-keywords": "Ключи",
    "organic-pages": "Страницы",
    "organic-pages-with-keys": "Страницы+ключи",
    "organic-competitors": "Конкуренты",
    "organic-lost": "Упущенные ключи",
    "links-backlinks": "Беклинки",
    "links-domains": "Домены-доноры",
    "links-anchors": "Анкоры",
    "links-ip": "IP-доноры",
    "links-outlinks": "Исходящие ссылки",
    "links-outlinks-domains": "Исходящие домены",
    "links-pages": "Страницы (ссылки)",
}


def fetch_report(api: KeysoClient, report: str, domain: str, base: str,
                 sort: str | None = None, filter_: str | None = None,
                 max_rows: int | None = None, per_page: int = 100) -> list[dict]:
    """Выкачивает один отчёт по домену. Возвращает строки (поля API)."""
    path, has_base, default_sort, _ = REPORTS[report]
    params = {"domain": domain}
    if has_base:
        params["base"] = base
    sort = sort or default_sort
    if sort:
        params["sort"] = sort
    if filter_:
        params["filter"] = filter_
    return api.fetch_all(path, params, per_page=per_page, max_rows=max_rows)


def save(rows: list[dict], out_dir: Path, stem: str, report: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    jpath = out_dir / f"{stem}.json"
    xpath = out_dir / f"{stem}.xlsx"
    jpath.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    df = pd.json_normalize(rows)
    df = df.rename(columns=ru_columns(report, df.columns))  # в xlsx — названия как в интерфейсе
    with pd.ExcelWriter(xpath, engine="openpyxl") as xw:
        df.to_excel(xw, sheet_name="data", index=False)
    print(f"Сохранено: {xpath} ({len(df)} строк) и {jpath.name}")
    return xpath


def run_bundle(api: KeysoClient, domain: str, base: str, reports: list[str],
               max_rows: int | None, per_page: int, out_dir: Path) -> None:
    """Все отчёты по домену в одну книгу: лист на отчёт + лист «Обзор»."""
    sheets: list[tuple[str, str, list[dict]]] = []
    index: list[dict] = []
    for report in reports:
        print(f"→ {report}")
        try:
            rows = fetch_report(api, report, domain, base, max_rows=max_rows, per_page=per_page)
        except RuntimeError as e:
            print(f"  пропуск ({e})")
            index.append({"Лист": "—", "Отчёт": report, "Строк": 0, "Описание": f"ошибка: {e}"})
            continue
        sheet = SHEET_NAMES.get(report, report)
        if not rows:
            index.append({"Лист": "—", "Отчёт": report, "Строк": 0, "Описание": "пусто"})
            continue
        sheets.append((sheet, report, rows))
        index.append({"Лист": sheet, "Отчёт": report, "Строк": len(rows),
                      "Описание": REPORTS[report][3]})

    if not sheets:
        print("Нет данных ни по одному отчёту — книга не создана.")
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"bundle_{domain}_{base}_{date.today().isoformat()}.xlsx"
    write_workbook(path, sheets, index_rows=index)
    print(f"\nКнига: {path}\nЛистов с данными: {len(sheets)}")


def run_group(api: KeysoClient, domains: list[str], base: str, top: int,
              name: str | None, max_rows: int | None, per_page: int, out_dir: Path) -> None:
    """Групповой отчёт по нескольким доменам в одну книгу.

    POST /report/group -> ожидание state -> 4 подотчёта листами (Домены, Ядро
    группы, Конкуренты, Страницы) + лист «Обзор».
    """
    body = {"base": base, "top": top, "domains": domains}
    if name:
        body["name"] = name
    print(f"Создаю групповой отчёт: {len(domains)} доменов, база {base}, охват топ-{top}")
    rid = api.post("/report/group", json=body)["rid"]
    print(f"  отчёт {rid}, жду готовности...")
    api.wait_job(f"/report/group/state/{rid}")

    sheets: list[tuple[str, str, list[dict]]] = []
    index: list[dict] = []
    for sheet, (tmpl, report, sort, desc) in GROUP_REPORTS.items():
        print(f"→ {sheet}")
        params = {"sort": sort} if sort else {}
        try:
            rows = api.fetch_all(tmpl.format(rid=rid), params, per_page=per_page, max_rows=max_rows)
        except RuntimeError as e:
            print(f"  пропуск ({e})")
            index.append({"Лист": "—", "Подотчёт": report, "Строк": 0, "Описание": f"ошибка: {e}"})
            continue
        if not rows:
            index.append({"Лист": "—", "Подотчёт": report, "Строк": 0, "Описание": "пусто"})
            continue
        sheets.append((sheet, report, rows))
        index.append({"Лист": sheet, "Подотчёт": report, "Строк": len(rows), "Описание": desc})

    if not sheets:
        print("Нет данных ни по одному подотчёту — книга не создана.")
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = (name or domains[0]).replace(" ", "-")[:40]
    path = out_dir / f"group_{slug}_{base}_{date.today().isoformat()}.xlsx"
    write_workbook(path, sheets, index_rows=index)
    print(f"\nКнига: {path}\nЛистов с данными: {len(sheets)} | rid={rid}")


def load_stoplist() -> list[str]:
    if not STOPLIST.exists():
        return []
    out = []
    for line in STOPLIST.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip().lower()
        if line:
            out.append(line)
    return out


def is_stop(domain: str, stop: list[str]) -> bool:
    domain = domain.lower().removeprefix("www.")
    return any(domain == s or domain.endswith("." + s) for s in stop)


def read_phrases(phrases: str | None, file: str | None) -> list[str]:
    if phrases:
        return [p.strip() for p in phrases.split(";") if p.strip()]
    if file:
        path = Path(file)
        if path.suffix.lower() in (".xlsx", ".xls"):
            return [str(p).strip() for p in pd.read_excel(path).iloc[:, 0].dropna()]
        return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    raise SystemExit("Нужен --phrases или --file")


def profile_domain(name: str, perc, pages: list[dict]) -> dict:
    """Метрики конкурента из его страниц: трафик по классам, топ-счётчики, поддомены."""
    traf = {"info": 0, "commercial": 0, "serm": 0, "other": 0}
    it10 = it50 = vis = 0
    subdomain = False
    for p in pages:
        url = p.get("url", "")
        v = p.get("vis") or 0
        traf[classify_url(url)] += v
        it10 += p.get("it10") or 0
        it50 += p.get("it50") or 0
        vis += v
        host = urlparse(url if "//" in url else "//" + url).netloc.lower().removeprefix("www.")
        if host and host != name and host.endswith("." + name):
            subdomain = True
    return {
        "Домен": name,
        "Доля по семантике %": perc,
        "Запросов в ТОП-10": it10,
        "Запросов в ТОП-50": it50,
        "Видимость": vis,
        "Страниц": len(pages),
        "Траф инфо": traf["info"],
        "Траф коммерция": traf["commercial"],
        "Траф SERM": traf["serm"],
        "Поддомены": "да" if subdomain else "нет",
    }


def to_markdown(rows: list[dict], cols: list[str]) -> str:
    def fmt(v):
        return f"{v:,}".replace(",", " ") if isinstance(v, (int, float)) else str(v)
    head = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    body = ["| " + " | ".join(fmt(r.get(c, "")) for c in cols) + " |" for r in rows]
    return "\n".join([head, sep, *body])


SCOUT_COLS = ["Домен", "Доля по семантике %", "Запросов в ТОП-10", "Запросов в ТОП-50",
              "Видимость", "Страниц", "Траф инфо", "Траф коммерция", "Траф SERM", "Поддомены"]


def scout_data(api: KeysoClient, phrases: list[str], base: str, keep: int,
               top: int, per_page: int) -> tuple[list[dict], list[dict], list[str]]:
    """Считает конкурентов по семантике: (таблица профилей, кандидаты, имена профилированных)."""
    print(f"scout: {len(phrases)} фраз, база {base}, охват топ-{top}")
    uid = api.post("/tools/concurents_by_keywords",
                   json={"base": base, "top": top, "list": phrases})["uid"]
    print(f"  задание {uid}, жду...")
    api.wait_job(f"/tools/concurents_by_keywords/state/{uid}")
    candidates = api.fetch_all(f"/tools/concurents_by_keywords/{uid}",
                               {"view": "organic", "base": base, "sort": "perc|desc"},
                               per_page=per_page)

    stop = load_stoplist()
    cand_rows: list[dict] = []
    kept: list[dict] = []
    for c in candidates:
        name = (c.get("name") or "").lower()
        excluded = is_stop(name, stop)
        cand_rows.append({"Домен": name, "Доля по семантике %": c.get("perc"),
                          "Запросов в ТОП-10 (сем.)": c.get("it10"),
                          "Исключён": "монстр" if excluded else ""})
        if not excluded and len(kept) < keep:
            kept.append(c)
    print(f"  кандидатов {len(candidates)}, отсеяно монстров "
          f"{sum(1 for r in cand_rows if r['Исключён'])}, берём {len(kept)}")

    perc_by = {(c.get("name") or "").lower(): c.get("perc") for c in kept}
    table, profiled = profile_domains(api, [(c.get("name") or "").lower() for c in kept],
                                      base, per_page, perc_by)
    return table, cand_rows, profiled


def profile_domains(api: KeysoClient, names: list[str], base: str, per_page: int,
                    perc_by: dict | None = None) -> tuple[list[dict], list[str]]:
    """Профилирует список доменов по их страницам: (таблица, имена успешно профилированных).

    Потолок страниц на домен — хвост с нулевым vis почти не влияет на трафик,
    но бережёт время и лимиты на больших сайтах.
    """
    perc_by = perc_by or {}
    pages_cap = 5000
    table: list[dict] = []
    profiled: list[str] = []
    for name in names:
        name = name.lower()
        print(f"→ {name}")
        try:
            pages = api.fetch_all("/report/simple/organic/sitepages",
                                  {"domain": name, "base": base, "sort": "it10|desc"},
                                  per_page=per_page, max_rows=pages_cap, progress=False,
                                  prepare_timeout=120)
        except RuntimeError as e:
            print(f"  пропуск {name} ({e})")
            table.append({"Домен": name, "Доля по семантике %": perc_by.get(name),
                          "Поддомены": "?", "Страниц": "ошибка"})
            continue
        table.append(profile_domain(name, perc_by.get(name), pages))
        profiled.append(name)
    return table, profiled


def run_scout(api: KeysoClient, phrases: list[str], base: str, keep: int,
              top: int, per_page: int, out_dir: Path) -> None:
    """Фаза 1: конкуренты по семантике, отсев монстров, профиль топ-keep."""
    table, cand_rows, _ = scout_data(api, phrases, base, keep, top, per_page)
    if not table:
        print("После отсева не осталось конкурентов — проверь стоп-лист/семантику.")
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = phrases[0].replace(" ", "-")[:30]
    path = out_dir / f"scout_{slug}_{base}_{date.today().isoformat()}.xlsx"
    write_workbook(path, [("Конкуренты", "scout", table), ("Кандидаты", "scout", cand_rows)])
    print("\n=== СВОДНАЯ ТАБЛИЦА КОНКУРЕНТОВ ===\n")
    print(to_markdown(table, SCOUT_COLS))
    print(f"\nКнига: {path}")


def band_of(my_pos) -> str | None:
    """Полоса возможности по моей текущей позиции (топ-1..3 — не возможность)."""
    if my_pos is None or my_pos > 50:
        return "нет в топ-50"
    if my_pos <= 3:
        return None
    if my_pos <= 10:
        return "подтянуть (4-10)"
    if my_pos <= 30:
        return "быстрые победы (11-30)"
    return "далеко (31-50)"


BAND_ORDER = ["быстрые победы (11-30)", "подтянуть (4-10)", "нет в топ-50", "далеко (31-50)"]


def gap_data(api: KeysoClient, my_domain: str, competitors: list[str], base: str,
             comp_top: int, max_rows: int | None, per_page: int
             ) -> tuple[list[dict], list[dict], list[dict]]:
    """Считает gap: (возможности, группы под страницы, обзор по полосам)."""
    print(f"gap: {my_domain} vs {len(competitors)} конкурентов, база {base}")
    print(f"→ мои ключи ({my_domain})")
    mine_rows = api.fetch_all("/report/simple/organic/keywords",
                              {"domain": my_domain, "base": base, "sort": "wsk|desc"},
                              per_page=per_page, max_rows=max_rows, progress=False, prepare_timeout=120)
    mine: dict[str, tuple] = {}
    for r in mine_rows:
        w = r.get("word")
        if not w:
            continue
        pos = r.get("pos")
        # храним ЛУЧШУЮ (минимальную) позицию клиента по фразе — иначе каннибализация
        # (две страницы по одному запросу) даёт ложные «возможности»
        if w not in mine or (pos is not None and (mine[w][0] is None or pos < mine[w][0])):
            mine[w] = (pos, r.get("url"))
    print(f"  моих ключей: {len(mine)}")

    opp: dict[str, dict] = {}
    for comp in competitors:
        if comp == my_domain:
            continue
        print(f"→ конкурент {comp} (их топ-{comp_top})")
        try:
            rows = api.fetch_all("/report/simple/organic/keywords",
                                 {"domain": comp, "base": base, "sort": "wsk|desc",
                                  "filter": f"pos<={comp_top}"},
                                 per_page=per_page, max_rows=max_rows, progress=False, prepare_timeout=120)
        except RuntimeError as e:
            print(f"  пропуск {comp} ({e})")
            continue
        for r in rows:
            w = r.get("word")
            if not w:
                continue
            my_pos, my_url = mine.get(w, (None, None))
            band = band_of(my_pos)
            if band is None:  # я уже в топ-3
                continue
            cpos, curl = r.get("pos"), r.get("url")
            e = opp.get(w)
            if e is None:
                opp[w] = {"Запрос": w, '"!Wordstat"': r.get("wsk") or 0, "Wordstat": r.get("ws") or 0,
                          "Полоса": band, "Моя позиция": my_pos, "Моя страница": my_url,
                          "Лучший конкурент": comp, "Его позиция": cpos, "Его URL": curl,
                          "Конкурентов": 1}
            else:
                e["Конкурентов"] += 1
                if cpos is not None and (e["Его позиция"] is None or cpos < e["Его позиция"]):
                    e["Лучший конкурент"], e["Его позиция"], e["Его URL"] = comp, cpos, curl

    if not opp:
        return [], [], []

    opportunities = sorted(opp.values(), key=lambda e: e['"!Wordstat"'], reverse=True)

    # группировка по странице конкурента (домен + путь: одинаковые пути разных
    # доменов — это разные страницы, их нельзя сливать)
    groups: dict[tuple, dict] = {}
    for e in opp.values():
        dom = e["Лучший конкурент"]
        path = e["Его URL"] or "(без URL)"
        key = (dom, path)
        full = dom + path if path.startswith("/") else path
        g = groups.setdefault(key, {"URL конкурента": full, "Домен": dom,
                                    "Запросов": 0, "Сумма !Wordstat": 0, "_my": set(), "_words": []})
        g["Запросов"] += 1
        g["Сумма !Wordstat"] += e['"!Wordstat"']
        g["_words"].append((e['"!Wordstat"'], e["Запрос"]))
        if e["Моя страница"]:
            g["_my"].add(e["Моя страница"])
    group_rows = []
    for g in sorted(groups.values(), key=lambda g: g["Сумма !Wordstat"], reverse=True):
        top_words = ", ".join(w for _, w in sorted(g["_words"], reverse=True)[:3])
        group_rows.append({
            "URL конкурента": g["URL конкурента"], "Домен": g["Домен"],
            "Запросов": g["Запросов"], "Сумма !Wordstat": g["Сумма !Wordstat"],
            "Моя страница": next(iter(g["_my"]), "—"),
            "Рекомендация": "оптимизировать" if g["_my"] else "создать",
            "Топ-запросы группы": top_words,
        })

    from collections import Counter
    by_band = Counter(e["Полоса"] for e in opp.values())
    wsk_by_band: Counter = Counter()
    for e in opp.values():
        wsk_by_band[e["Полоса"]] += e['"!Wordstat"']
    overview = [{"Полоса": b, "Запросов": by_band[b], "Сумма !Wordstat": wsk_by_band[b]}
                for b in BAND_ORDER if by_band[b]]
    overview.append({"Полоса": "ИТОГО", "Запросов": len(opp),
                     "Сумма !Wordstat": sum(wsk_by_band.values())})
    return opportunities, group_rows, overview


def run_gap(api: KeysoClient, my_domain: str, competitors: list[str], base: str,
            comp_top: int, max_rows: int | None, per_page: int, out_dir: Path) -> None:
    """Фаза 2: запросы, где конкуренты в топ-comp_top, а мой домен нет (или стоит низко)."""
    opportunities, group_rows, overview = gap_data(api, my_domain, competitors, base,
                                                    comp_top, max_rows, per_page)
    if not opportunities:
        print("Возможностей не найдено (мой домен уже сильнее конкурентов или пустые данные).")
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"gap_{my_domain}_{base}_{date.today().isoformat()}.xlsx"
    write_workbook(path, [
        ("Возможности", "gap", opportunities),
        ("Группы под страницы", "gap", group_rows),
    ], index_rows=overview)
    print("\n=== ОБЗОР ВОЗМОЖНОСТЕЙ ===\n")
    print(to_markdown(overview, ["Полоса", "Запросов", "Сумма !Wordstat"]))
    print(f"\nГрупп под страницы: {len(group_rows)}. Топ-5 по потенциалу:\n")
    print(to_markdown(group_rows[:5],
                      ["URL конкурента", "Запросов", "Сумма !Wordstat", "Рекомендация"]))
    print(f"\nКнига: {path}")


def matrix_data(api: KeysoClient, my_domain: str, competitors: list[str],
                phrases: list[str], base: str) -> tuple[list[dict], list[str], int]:
    """Считает матрицу позиций: (строки, колонки, число фраз с отставанием)."""
    domains = [my_domain] + [c for c in competitors if c != my_domain]
    print(f"matrix: {len(phrases)} фраз × {len(domains)} доменов, база {base}")
    rows = []
    behind = 0
    for i, ph in enumerate(phrases, 1):
        row = {"Запрос": ph}
        wsk = None
        for d in domains:
            try:
                r = api.get("/report/simple/organic/keywords",
                            {"domain": d, "base": base, "filter": f"word={ph}", "per_page": 20})
            except RuntimeError:
                row[d] = "?"
                continue
            data = r.get("data", [])
            # лучшая (минимальная) позиция среди всех страниц домена по фразе
            positions = [x.get("pos") for x in data if x.get("pos") is not None]
            row[d] = min(positions) if positions else "—"
            if data:
                wsk = wsk or data[0].get("wsk")
        row['"!Wordstat"'] = wsk or 0
        my = row.get(my_domain)
        comp_pos = [row[d] for d in competitors if isinstance(row.get(d), int)]
        best = min(comp_pos) if comp_pos else None
        row["Лучший у конк."] = best if best is not None else "—"
        if best is not None and (not isinstance(my, int) or my > best):
            behind += 1
        rows.append(row)
        print(f"  {i}/{len(phrases)}: {ph}")

    rows.sort(key=lambda r: r['"!Wordstat"'], reverse=True)
    cols = ["Запрос", '"!Wordstat"', my_domain,
            *[c for c in competitors if c != my_domain], "Лучший у конк."]
    return [{c: r.get(c, "") for c in cols} for r in rows], cols, behind


def run_matrix(api: KeysoClient, my_domain: str, competitors: list[str],
               phrases: list[str], base: str, out_dir: Path) -> None:
    """Матрица позиций: приоритетные фразы × [мой домен + конкуренты]. Слайды 12–13 КП."""
    rows, cols, behind = matrix_data(api, my_domain, competitors, phrases, base)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"matrix_{my_domain}_{base}_{date.today().isoformat()}.xlsx"
    write_workbook(path, [("Матрица позиций", "matrix", rows)])
    print(f"\n=== МАТРИЦА ПОЗИЦИЙ ({my_domain}) ===")
    print(f"Отстаём от конкурентов по {behind} из {len(rows)} фраз\n")
    print(to_markdown(rows, cols))
    print(f"\nКнига: {path}")


def run_presale(api: KeysoClient, my_domain: str, phrases: list[str], base: str,
                keep: int, vs_top: int, comp_top: int, per_page: int, out_dir: Path,
                competitors: list[str] | None = None) -> None:
    """Пресейл-пак в одну книгу по разделам.

    По умолчанию сам ищет конкурентов (scout). Если задан competitors (--vs) —
    использует их напрямую (профилирует, без разведки/листа «Кандидаты»).
    """
    print("=== ПРЕСЕЙЛ-ПАК ===")
    print(f"Клиент: {my_domain} | база {base} | фраз: {len(phrases)}\n")

    cand_rows: list[dict] = []
    if competitors:
        competitors = [d for d in competitors if not is_stop(d, [my_domain])]
        print(f"--- Шаг 1/3: профиль заданных конкурентов ({len(competitors)}) ---")
        scout_table, _ = profile_domains(api, competitors, base, per_page)
    else:
        print("--- Шаг 1/3: разведка конкурентов (scout) ---")
        scout_table, cand_rows, profiled = scout_data(api, phrases, base, keep, top=10, per_page=per_page)
        # сам клиент и его поддомены (региональные зеркала) — не конкуренты
        competitors = [d for d in profiled if not is_stop(d, [my_domain])][:vs_top]
    if not competitors:
        print("Нет конкурентов для анализа — задай --vs или проверь семантику/стоп-лист.")
        return
    print(f"\nКонкуренты для матрицы и gap: {', '.join(competitors)}")

    print("\n--- Шаг 2/3: матрица позиций (matrix) ---")
    matrix_rows, matrix_cols, behind = matrix_data(api, my_domain, competitors, phrases, base)

    print("\n--- Шаг 3/3: точки роста (gap) ---")
    opportunities, group_rows, gap_overview = gap_data(api, my_domain, competitors, base,
                                                       comp_top, max_rows=3000, per_page=per_page)

    # сводка пресейла (лист «Обзор»)
    gap_total = next((r for r in gap_overview if r["Полоса"] == "ИТОГО"), {})
    quick = next((r for r in gap_overview if r["Полоса"].startswith("быстрые")), {})
    overview = [
        {"Показатель": "Клиент", "Значение": my_domain},
        {"Показатель": "База (регион)", "Значение": base},
        {"Показатель": "Приоритетных фраз", "Значение": len(phrases)},
        {"Показатель": "Конкуренты в анализе", "Значение": ", ".join(competitors)},
        {"Показатель": "Отстаём в матрице", "Значение": f"{behind} из {len(matrix_rows)} фраз"},
        {"Показатель": "Всего возможностей (gap)", "Значение": gap_total.get("Запросов", 0)},
        {"Показатель": "Их суммарная частотность", "Значение": gap_total.get("Сумма !Wordstat", 0)},
        {"Показатель": "из них быстрые победы (11-30)", "Значение": quick.get("Запросов", 0)},
        {"Показатель": "Групп под страницы", "Значение": len(group_rows)},
    ]

    sheets = [
        ("Конкуренты", "scout", scout_table),
        ("Матрица позиций", "matrix", matrix_rows),
    ]
    if opportunities:
        sheets.append(("Возможности", "gap", opportunities))
        sheets.append(("Группы под страницы", "gap", group_rows))
    if cand_rows:
        sheets.append(("Кандидаты (отсев)", "scout", cand_rows))

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{my_domain}_{base}.xlsx"  # итоговый файл клиента, перезаписывается
    write_workbook(path, sheets, index_rows=overview)

    print("\n=== ГОТОВО: ПРЕСЕЙЛ-ПАК ===")
    print(to_markdown(overview, ["Показатель", "Значение"]))
    print(f"\nКнига ({len(sheets)} листов + Обзор): {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    reports_help = "\n".join(f"  {k:26} {v[3]}" for k, v in REPORTS.items())
    ap.add_argument("report", choices=[*REPORTS, "bundle", "group", "scout", "gap", "matrix",
                                       "presale", "limits"],
                    help=f"Тип отчёта:\n{reports_help}\n"
                         "  bundle — все отчёты по домену в одну книгу (лист на отчёт)\n"
                         "  group  — групповой отчёт по нескольким доменам (--domains) в одну книгу\n"
                         "  scout  — конкуренты по семантике (--phrases): отсев монстров + профиль\n"
                         "  gap    — мой домен (--domain) vs конкуренты (--vs): упущенные запросы + группы\n"
                         "  matrix — матрица позиций: приоритетные фразы (--phrases) × я + конкуренты (--vs)\n"
                         "  presale— пресейл-пак: scout+matrix+gap по --domain и --phrases в одну книгу\n"
                         "  limits — остатки лимитов тарифа")
    ap.add_argument("--domain", help="Домен (обязателен для отчётов по одному домену и для gap)")
    ap.add_argument("--domains", help="Список доменов через запятую (для group)")
    ap.add_argument("--vs", help="Конкуренты через запятую (для gap)")
    ap.add_argument("--comp-top", type=int, default=10,
                    help="gap: считать возможностью запросы, где конкурент в топ-N (default 10)")
    ap.add_argument("--vs-top", type=int, default=4,
                    help="presale: сколько конкурентов из scout брать в matrix/gap (default 4)")
    ap.add_argument("--phrases", help='Фразы через ";" (для scout)')
    ap.add_argument("--file", help="Файл с фразами txt/xlsx (для scout)")
    ap.add_argument("--keep", type=int, default=10, help="scout: сколько конкурентов оставить (default 10)")
    ap.add_argument("--group-name", help="Имя группового отчёта (для group)")
    ap.add_argument("--top", type=int, default=10, choices=[10, 50],
                    help="Охват позиций для группового отчёта (10 или 50, default 10)")
    ap.add_argument("--base", default="msk", choices=sorted(BASES),
                    help="Региональная база для органики (default: msk — Яндекс, Москва)")
    ap.add_argument("--sort", help="Сортировка field|asc|desc (default — своя у каждого отчёта)")
    ap.add_argument("--filter", dest="filter_", help='Фильтр Keys.so, напр. "dr>30" или "word LIKE купить"')
    ap.add_argument("--max-rows", type=int, help="Ограничить число строк (для bundle/group — на каждый лист)")
    ap.add_argument("--per-page", type=int, default=100)
    ap.add_argument("--reports", help="bundle: список отчётов через запятую (default — все по домену)")
    ap.add_argument("--out", help="Каталог для результата (default: data/keysso/<домен>/)")
    ap.add_argument("--config", help="Путь к .env с KEYSSO_TOKEN (по умолчанию configs/keysso/.env)")
    args = ap.parse_args()

    api = KeysoClient(config_path=args.config)

    if args.report == "limits":
        print(json.dumps(api.limits(), ensure_ascii=False, indent=1))
        return

    def norm(d: str) -> str:
        return d.lower().strip().removeprefix("https://").removeprefix("http://").strip("/")

    if args.report == "group":
        if not args.domains:
            ap.error("--domains обязателен для group (список доменов через запятую)")
        domains = [norm(d) for d in args.domains.split(",") if d.strip()]
        if len(domains) < 2:
            ap.error("для группового отчёта нужно минимум 2 домена")
        # проект — по первому домену (или имени группы)
        out_dir = Path(args.out) if args.out else subject_dir(args.group_name or domains[0]) / "raw"
        run_group(api, domains, args.base, args.top, args.group_name,
                  args.max_rows, args.per_page, out_dir)
        return

    if args.report == "scout":
        phrases = read_phrases(args.phrases, args.file)
        # проект — по домену, если задан, иначе по первой фразе; scout в корне проекта
        out_dir = Path(args.out) if args.out else subject_dir(args.domain or phrases[0])
        run_scout(api, phrases, args.base, args.keep, args.top, args.per_page, out_dir)
        return

    if args.report == "gap":
        if not args.domain:
            ap.error("--domain (мой домен) обязателен для gap")
        if not args.vs:
            ap.error("--vs (конкуренты через запятую) обязателен для gap")
        competitors = [norm(d) for d in args.vs.split(",") if d.strip()]
        out_dir = Path(args.out) if args.out else subject_dir(args.domain) / "raw"
        run_gap(api, norm(args.domain), competitors, args.base,
                args.comp_top, args.max_rows, args.per_page, out_dir)
        return

    if args.report == "matrix":
        if not args.domain:
            ap.error("--domain (мой домен) обязателен для matrix")
        if not args.vs:
            ap.error("--vs (конкуренты через запятую) обязателен для matrix")
        competitors = [norm(d) for d in args.vs.split(",") if d.strip()]
        phrases = read_phrases(args.phrases, args.file)
        out_dir = Path(args.out) if args.out else subject_dir(args.domain) / "raw"
        run_matrix(api, norm(args.domain), competitors, phrases, args.base, out_dir)
        return

    if args.report == "presale":
        if not args.domain:
            ap.error("--domain (домен клиента) обязателен для presale")
        phrases = read_phrases(args.phrases, args.file)
        competitors = [norm(d) for d in args.vs.split(",") if d.strip()] if args.vs else None
        # итоговый файл — в корне папки-проекта клиента
        out_dir = Path(args.out) if args.out else subject_dir(args.domain)
        run_presale(api, norm(args.domain), phrases, args.base, args.keep,
                    args.vs_top, args.comp_top, args.per_page, out_dir, competitors)
        return

    if not args.domain:
        ap.error("--domain обязателен для этого отчёта")
    domain = norm(args.domain)
    out_dir = Path(args.out) if args.out else subject_dir(domain) / "raw"

    if args.report == "bundle":
        if args.reports:
            reports = [r.strip() for r in args.reports.split(",") if r.strip()]
            bad = [r for r in reports if r not in REPORTS]
            if bad:
                ap.error(f"неизвестные отчёты: {', '.join(bad)}")
        else:
            reports = list(REPORTS)
        print(f"bundle для {domain} (база {args.base}): {len(reports)} отчётов")
        run_bundle(api, domain, args.base, reports, args.max_rows, args.per_page, out_dir)
        return

    has_base = REPORTS[args.report][1]
    print(f"{args.report} для {domain}" + (f" (база {args.base})" if has_base else ""))
    rows = fetch_report(api, args.report, domain, args.base, args.sort,
                        args.filter_, args.max_rows, args.per_page)
    if not rows:
        print("Пустой результат — проверь домен/базу/фильтр.")
        return

    base_tag = f"_{args.base}" if has_base else ""
    save(rows, out_dir, f"{args.report}_{domain}{base_tag}_{date.today().isoformat()}", args.report)


if __name__ == "__main__":
    main()
