"""
Скилл: Съём позиций.
Точка входа. Оркестратор: один SERP на ключ → позиции + конкуренты.
"""

import argparse
import io
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

# На Windows консоль по умолчанию cp1252 — ломает кириллицу. Переключаем на UTF-8.
if sys.platform == "win32" and hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from fetcher import (
    fetch_serps, positions_from_serps, competitors_from_serps, _normalize_domain, check_keys,
)
from cache import load_cache, save_cache
from validate_input import validate_excel
from region_resolver import resolve_yandex, resolve_google, xmlriver_country_id


def _pick(matches, city, label):
    """Единственное совпадение региона или None (с выводом причины)."""
    if not matches:
        print(f"[ERROR] Город/регион '{city}' не найден в справочнике {label}.")
        return None
    if len(matches) > 1:
        print(f"[ERROR] Несколько совпадений для '{city}' в {label}:")
        for m in matches:
            country = f" ({m[2]})" if len(m) > 2 else ""
            print(f"  {m[0]}: {m[1]}{country}")
        print("Уточните название города." if label == "google" else "Уточните название или используйте --region <код>.")
        return None
    return matches[0]


def _load_keywords(path):
    """Читает ключи из .csv или .xlsx (баг: раньше всегда read_excel → падал на csv)."""
    if Path(path).suffix.lower() == ".csv":
        df = pd.read_csv(path)
    else:
        df = pd.read_excel(path)
    values = df["keyword"].dropna().astype(str).str.strip()
    return list(dict.fromkeys(value for value in values if value))


def _print_stats(results, engine):
    total = len(results)
    errors = sum(1 for r in results if r["position"] == -1)
    found = sum(1 for r in results if r["position"] > 0)
    top10 = sum(1 for r in results if 1 <= r["position"] <= 10)
    avg = sum(r["position"] for r in results if r["position"] > 0) / found if found else 0
    print(f"Всего ключей: {total}")
    if errors:
        print(f"Ошибок запроса (position=-1, не кэшированы): {errors}")
    scope = "Яндекс: запрошено до 100 результатов" if engine == "yandex" else "Google: собраны страницы 1–3"
    print(f"Найдено в полученной выдаче: {found} ({scope})")
    print(f"В ТОП-10: {top10}  |  Средняя среди найденных: {avg:.1f}")


def main():
    parser = argparse.ArgumentParser(description="Съём позиций через XMLRiver")
    parser.add_argument("--input", required=True, help="Excel/CSV с колонкой keyword")
    parser.add_argument("--domain", required=True, help="Домен для проверки")
    parser.add_argument("--region", default=213, type=int, help="Код региона Яндекса (213 = Москва)")
    parser.add_argument("--city", help="Название города/региона. Альтернатива --region.")
    parser.add_argument("--engine", default="yandex", choices=["yandex", "google", "both"],
                        help="Поисковая система (both — обе)")
    # Старый флаг: API теперь всегда реальный, флаг принимается и ни на что не влияет
    parser.add_argument("--real", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--output", default=None,
                        help="Новый путь к Excel. По умолчанию: data/<домен>_<движок>_<дата-время>.xlsx в папке инструмента")
    parser.add_argument("--threads", default=8, type=int, help="Потоки (по умолчанию 8)")
    parser.add_argument("--competitors", action=argparse.BooleanOptionalAction, default=True,
                        help="Собирать ТОП-N конкурентов из того же SERP (по умолчанию ДА; --no-competitors — отключить)")
    parser.add_argument("--top-n", default=10, type=int, help="Сколько конкурентов (по умолчанию 10)")
    args = parser.parse_args()

    if args.threads < 1 or args.top_n < 1:
        parser.error("--threads и --top-n должны быть положительными числами")
    if args.output and Path(args.output).exists():
        parser.error("Выходной файл уже существует. Выберите новое имя через --output.")

    # 0. Ключи XMLRiver — сразу, без них дальше идти незачем
    try:
        check_keys()
    except ValueError as e:
        sys.exit(f"[ERROR] {e}")

    # 1. Валидация и загрузка ключей
    print("-> Валидация входных данных...")
    ok, err = validate_excel(args.input)
    if not ok:
        print(f"[ERROR] {err}")
        return 1
    keywords = _load_keywords(args.input)
    print(f"[OK] Ключей для проверки: {len(keywords)}")

    engines = ["yandex", "google"] if args.engine == "both" else [args.engine]

    # 2. Разрешение региона
    region_yandex = args.region
    google_loc = None
    google_country = None
    if args.city:
        if "yandex" in engines:
            m = _pick(resolve_yandex(args.city), args.city, "yandex")
            if m is None:
                return 1
            region_yandex, name = m[0], m[1]
            print(f"-> Регион Яндекса: {name} (id={region_yandex})")
        if "google" in engines:
            g = resolve_google(args.city)
            if len(g) == 1:
                google_loc, gname, iso = g[0]
                google_country = xmlriver_country_id(iso)
                print(f"-> Google: {gname} (loc={google_loc}, country={google_country}/{iso})")
            elif len(g) > 1:
                _pick(g, args.city, "google")   # покажет варианты
                return 1
            else:
                print(f"[ERROR] Google: город '{args.city}' не разрешён. Уточните его название; запросы не выполнены.")
                return 1

    # 3. Съём: один SERP на ключ, из него — позиции и конкуренты
    cache = load_cache()
    positions, competitors = {}, {}
    for engine in engines:
        print(f"-> {engine}: домен {args.domain}")
        serps = fetch_serps(
            keywords, engine=engine, region=region_yandex,
            google_loc=google_loc, google_country=google_country,
            cache=cache, max_workers=args.threads,
        )
        positions[engine] = positions_from_serps(serps, args.domain)
        if args.competitors:
            competitors[engine] = competitors_from_serps(serps, args.top_n)
    save_cache(cache)

    # 4. Сохранение результатов — осмысленное имя: домен + дата
    if args.output:
        output_path = Path(args.output)
    else:
        slug = _normalize_domain(args.domain)
        stamp = datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f')
        output_path = Path(__file__).resolve().parent / "data" / f"{slug}_{args.engine}_{stamp}.xlsx"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if len(engines) == 1 and not args.competitors:
        pd.DataFrame(positions[engines[0]]).to_excel(output_path, index=False)
    else:
        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            for engine in engines:
                pd.DataFrame(positions[engine]).to_excel(writer, sheet_name=f"positions_{engine}", index=False)
            for engine in engines:
                if args.competitors:
                    pd.DataFrame(competitors[engine]).to_excel(writer, sheet_name=f"competitors_{engine}", index=False)
    print(f"[OK] Результат сохранён: {output_path}")

    # 5. Статистика
    for engine in engines:
        print(f"\n=== Статистика {engine} ===")
        _print_stats(positions[engine], engine)
    return 1 if any(row["position"] == -1 for values in positions.values() for row in values) else 0


if __name__ == "__main__":
    sys.exit(main())
