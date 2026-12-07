"""Семантика Keys.so: подсказки, похожие запросы, расширение фраз, частотности.

Примеры:
    python semantics.py suggest --file phrases.txt --region 1
    python semantics.py similar --keyword "пластиковые окна" --base msk
    python semantics.py extend --file phrases.txt --similarity 30 --tails
    python semantics.py frequency --phrases "одежда; одежда для беременных"
    python semantics.py bundle --keyword "пластиковые окна"   # всё по ключу в одну книгу

Вход для списковых команд: --file (txt по фразе на строку, или xlsx — первая
колонка) либо --phrases "фраза1; фраза2".
Результат: data/keysso/semantics/<команда>_<дата>.xlsx и .json
Для bundle — одна книга semantics_<ключ>_<база>_<дата>.xlsx (лист на инструмент).
"""

import argparse
import io
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import requests

# На Windows консоль по умолчанию cp1252 — ломает кириллицу и «→». Переключаем на UTF-8.
if sys.platform == "win32" and hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from client import BASES, KeysoClient
from fields import ru_columns
from workbook import write_workbook

import re

DATA_ROOT = Path(__file__).resolve().parents[2] / "data" / "keysso"


def slug(s: str) -> str:
    return re.sub(r"[^\w.]+", "-", s.strip().lower()).strip("-.")[:60] or "_"


def subj_raw(subject: str, out: str | None) -> str:
    """Папка сырья проекта по фразе: data/keysso/<фраза>/raw (или явный --out)."""
    return out or str(DATA_ROOT / slug(subject) / "raw")


def read_phrases(args) -> list[str]:
    if args.phrases:
        return [p.strip() for p in args.phrases.split(";") if p.strip()]
    if args.file:
        path = Path(args.file)
        if path.suffix.lower() in (".xlsx", ".xls"):
            col = pd.read_excel(path).iloc[:, 0]
            return [str(p).strip() for p in col.dropna()]
        return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    raise SystemExit("Нужен --file или --phrases")


def save(rows: list[dict], stem: str, out: str | None, report: str) -> None:
    out_dir = Path(out) if out else DATA_ROOT
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{stem}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    df = pd.json_normalize(rows)
    df = df.rename(columns=ru_columns(report, df.columns))  # в xlsx — названия как в интерфейсе
    df.to_excel(out_dir / f"{stem}.xlsx", sheet_name="data", index=False)
    print(f"Сохранено: {out_dir / (stem + '.xlsx')} ({len(df)} строк) и {stem}.json")


def wait_ready(api: KeysoClient, state_path: str, timeout: float = 600.0) -> None:
    """Опрос async-задания (делегирует в KeysoClient.wait_job)."""
    api.wait_job(state_path, timeout=timeout)


def fetch_suggest(api: KeysoClient, phrases: list[str], region: int) -> list[dict]:
    """Парсер поисковых подсказок. API отдаёт ссылку на CSV — скачиваем."""
    print(f"suggest: {len(phrases)} исходных фраз, регион {region}")
    resp = api.post("/tools/suggest", json={"list": phrases, "region": region})
    link = resp.get("link")
    if not link:
        raise RuntimeError(f"Нет ссылки на файл в ответе: {resp}")
    print(f"  скачиваю {link}")
    csv_bytes = requests.get(link, timeout=120).content
    df = pd.read_csv(io.BytesIO(csv_bytes), sep=None, engine="python", encoding="utf-8-sig")
    df.columns = [str(c).lstrip("﻿").strip() for c in df.columns]
    df = df.drop(columns=[c for c in df.columns if c.startswith("Unnamed")], errors="ignore")
    return df.to_dict("records")


def fetch_similar(api: KeysoClient, keyword: str, base: str, filter_: str | None,
                  max_rows: int | None, per_page: int) -> list[dict]:
    """Похожие запросы к одному ключевому слову (word, cnt, ws, wsk)."""
    params = {"keyword": keyword, "base": base}
    if filter_:
        params["filter"] = filter_
    return api.fetch_all("/report/simple/similarkeys", params,
                         per_page=per_page, max_rows=max_rows)


def fetch_extend(api: KeysoClient, phrases: list[str], base: str, similarity: int,
                 tails: bool, max_rows: int | None, per_page: int) -> list[dict]:
    """Расширение фраз: POST задания -> опрос state -> выгрузка результата."""
    body = {"base": base, "list": phrases,
            "config": {"similarity": similarity, "deleteDuplicate": True, "additions": tails}}
    print(f"extend: {len(phrases)} фраз, база {base}, похожесть {similarity}, хвосты {tails}")
    uid = api.post("/tools/extended_keywords", json=body)["uid"]
    print(f"  задание {uid}")
    wait_ready(api, f"/tools/extended_keywords/state/{uid}")
    return api.fetch_all(f"/tools/extended_keywords/{uid}", {},
                         per_page=per_page, max_rows=max_rows)


def fetch_frequency(api: KeysoClient, phrases: list[str], base: str,
                    max_rows: int | None, per_page: int) -> list[dict]:
    """Частотности (ws/wsk) по своему списку фраз."""
    print(f"frequency: {len(phrases)} фраз, база {base}")
    uid = api.post("/tools/keywords_by_list", json={"base": base, "list": phrases})["uid"]
    print(f"  задание {uid}")
    return api.fetch_all(f"/tools/keywords_by_list/{uid}", {"base": base},
                         per_page=per_page, max_rows=max_rows)


def cmd_suggest(api: KeysoClient, args) -> None:
    phrases = read_phrases(args)
    rows = fetch_suggest(api, phrases, args.region)
    save(rows, f"suggest_{date.today().isoformat()}", subj_raw(phrases[0], args.out), "suggest")


def cmd_similar(api: KeysoClient, args) -> None:
    if not args.keyword:
        raise SystemExit("Нужен --keyword")
    rows = fetch_similar(api, args.keyword, args.base, args.filter_, args.max_rows, args.per_page)
    stem = f"similar_{args.keyword.replace(' ', '-')[:40]}_{args.base}_{date.today().isoformat()}"
    save(rows, stem, subj_raw(args.keyword, args.out), "similar")


def cmd_extend(api: KeysoClient, args) -> None:
    phrases = read_phrases(args)
    rows = fetch_extend(api, phrases, args.base, args.similarity,
                        args.tails, args.max_rows, args.per_page)
    save(rows, f"extend_{args.base}_{date.today().isoformat()}", subj_raw(phrases[0], args.out), "extend")


def cmd_frequency(api: KeysoClient, args) -> None:
    phrases = read_phrases(args)
    rows = fetch_frequency(api, phrases, args.base, args.max_rows, args.per_page)
    save(rows, f"frequency_{args.base}_{date.today().isoformat()}", subj_raw(phrases[0], args.out), "frequency")


def cmd_bundle(api: KeysoClient, args) -> None:
    """Вся семантика в одну книгу.

    --keyword «...» → книга по одному ключу (Похожие + Расширение + Частотности + Подсказки).
    --phrases/--file (список) → книга по списку сидов (Расширение + Частотности + Подсказки;
    «Похожие» пропускаются — этот инструмент работает только с одним ключом).
    """
    if args.keyword:
        seeds = [args.keyword]
    else:
        seeds = read_phrases(args)  # из --phrases / --file
    single = len(seeds) == 1
    label = seeds[0] if single else f"{len(seeds)}-фраз"

    plan = []
    if single:
        plan.append(("Похожие", "similar", "Похожие запросы к ключу (Похожесть %, ws, wsk)",
                     lambda: fetch_similar(api, seeds[0], args.base, args.filter_, args.max_rows, args.per_page)))
    plan += [
        ("Расширение", "extend", f"Расширение семантики из {len(seeds)} сид-фраз (база Keys.so)",
         lambda: fetch_extend(api, seeds, args.base, args.similarity, args.tails, args.max_rows, args.per_page)),
        ("Частотности", "frequency", "Частотности ws/wsk/superwsk по сид-фразам",
         lambda: fetch_frequency(api, seeds, args.base, args.max_rows, args.per_page)),
        ("Подсказки", "suggest", "Поисковые подсказки Яндекса по сид-фразам",
         lambda: fetch_suggest(api, seeds, args.region)),
    ]
    sheets: list[tuple[str, str, list[dict]]] = []
    index: list[dict] = []
    for sheet, report, desc, fn in plan:
        print(f"→ {report}")
        try:
            rows = fn()
        except (RuntimeError, SystemExit) as e:
            print(f"  пропуск ({e})")
            index.append({"Лист": "—", "Отчёт": report, "Строк": 0, "Описание": f"ошибка: {e}"})
            continue
        if not rows:
            index.append({"Лист": "—", "Отчёт": report, "Строк": 0, "Описание": "пусто"})
            continue
        sheets.append((sheet, report, rows))
        index.append({"Лист": sheet, "Отчёт": report, "Строк": len(rows), "Описание": desc})
    if not sheets:
        print("Нет данных — книга не создана.")
        return
    out_dir = Path(args.out) if args.out else DATA_ROOT / slug(seeds[0])  # корень папки-фразы
    path = out_dir / f"semantics_{label.replace(' ', '-')[:40]}_{args.base}_{date.today().isoformat()}.xlsx"
    out_dir.mkdir(parents=True, exist_ok=True)
    write_workbook(path, sheets, index_rows=index)
    print(f"\nКнига: {path}\nЛистов с данными: {len(sheets)}")


COMMANDS = {
    "suggest": cmd_suggest,
    "similar": cmd_similar,
    "extend": cmd_extend,
    "frequency": cmd_frequency,
    "bundle": cmd_bundle,
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=COMMANDS,
                    help="suggest — поисковые подсказки; similar — похожие запросы; "
                         "extend — расширение фраз из базы; frequency — частотности по списку; "
                         "bundle — всё по одному --keyword в одну книгу")
    ap.add_argument("--file", help="Файл с фразами: txt (по строке) или xlsx (первая колонка)")
    ap.add_argument("--phrases", help='Фразы строкой через ";"')
    ap.add_argument("--keyword", help="Ключевое слово (для similar)")
    ap.add_argument("--base", default="msk", choices=sorted(BASES),
                    help="Региональная база (default: msk)")
    ap.add_argument("--region", type=int, default=1,
                    help="Регион Яндекса для suggest (default: 1 — Москва)")
    ap.add_argument("--similarity", type=int, default=30, help="Похожесть для extend, 5–100")
    ap.add_argument("--tails", action="store_true", help="extend: добавить «хвосты» исходных фраз")
    ap.add_argument("--filter", dest="filter_", help="Фильтр Keys.so (для similar)")
    ap.add_argument("--max-rows", type=int)
    ap.add_argument("--per-page", type=int, default=100)
    ap.add_argument("--out", help="Каталог результата (default: data/keysso/semantics/)")
    ap.add_argument("--config", help="Путь к .env с KEYSSO_TOKEN")
    args = ap.parse_args()

    COMMANDS[args.command](KeysoClient(config_path=args.config), args)


if __name__ == "__main__":
    main()
