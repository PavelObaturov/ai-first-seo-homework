"""
Скилл: Выгрузка Яндекс.Метрика
Точка входа.

Запуск: python run.py --counter-id 12345678
       Токен — из configs/metrica/.env. Счётчик — из --counter-id
       Мок-режима нет: без токена скилл останавливается с ошибкой.
       (в проде подтягивается из Паспорта проектов, не из .env).
"""

import argparse
import json
import sys
from datetime import date
import metrica_client as client
import requests
from pathlib import Path

from metrica_client import (
    get_visits_by_url, get_monthly_trend, get_goals,
    get_traffic_sources, get_search_phrases, get_by_device, get_geography,
    get_session_length_by_url, get_summary,
)
from exporter import to_excel

BASE = Path(__file__).resolve().parents[2]            # корень проекта
ENV_PATH = BASE / "configs" / "metrica" / ".env"
DEFAULT_OUT = BASE / "data" / "metrica" / "metrica.xlsx"


def load_env(path):
    """Простой парсер .env → dict (без внешних зависимостей)."""
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def main():
    parser = argparse.ArgumentParser(description="Выгрузка Яндекс.Метрики")
    parser.add_argument("--counter-id", required=True, help="ID счётчика из подтверждённых входных данных")
    parser.add_argument("--days", default=30, type=int, help="Период в днях")
    parser.add_argument("--end-date", required=True, help="Последний день данных YYYY-MM-DD")
    parser.add_argument("--limit", type=int, default=100, help="Предел строк одного разреза")
    parser.add_argument("--months", type=int, default=3, help="Число месяцев тренда, 1..12")
    parser.add_argument("--output", required=True, help="Новый путь к Excel")
    # Старый флаг: API теперь всегда реальный, флаг принимается и ни на что не влияет
    parser.add_argument("--real", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if not args.counter_id.isdigit():
        parser.error("counter-id должен содержать цифры")
    try:
        date.fromisoformat(args.end_date)
    except ValueError:
        parser.error("end-date должен быть датой YYYY-MM-DD")
    if not 1 <= args.days <= 366 or not 1 <= args.limit <= 10000 or not 1 <= args.months <= 12:
        parser.error("Некорректные days/limit/months")
    output_path = Path(args.output)
    if output_path.exists() or output_path.with_suffix(".json").exists():
        parser.error("Выходной файл уже существует")
    env = load_env(ENV_PATH)
    token = env.get("YANDEX_METRICA_TOKEN")
    counter_id = args.counter_id  # per-project — из Паспорта проектов / --counter-id, не из .env

    if not counter_id:
        raise SystemExit("Укажи счётчик: --counter-id 12345678 (в проде — из Паспорта проектов)")
    if not token:
        raise SystemExit(f"[ERROR] Заполни YANDEX_METRICA_TOKEN в {ENV_PATH} (см. README.md). "
                         "Мок-режима нет: без токена скилл не запускается.")

    print(f"-> Выгрузка Метрики для счётчика {counter_id} ({args.days} дн.)")

    client.configure(args.end_date,days=args.days,limit=args.limit,request_budget=50)
    summary = get_summary(counter_id, token, days=args.days)
    visits = get_visits_by_url(counter_id, token, days=args.days)
    sessions = get_session_length_by_url(counter_id, token, days=args.days)
    sources = get_traffic_sources(counter_id, token, days=args.days)
    devices = get_by_device(counter_id, token, days=args.days)
    geo = get_geography(counter_id, token, days=args.days)
    phrases = get_search_phrases(counter_id, token, days=args.days)
    trend = get_monthly_trend(counter_id, token, months=args.months)
    goals = get_goals(counter_id, token, goal_id=1, days=args.days)

    print(f"-> URL: {len(visits)}, Источников: {len(sources)}, Устройств: {len(devices)}, "
          f"Городов: {len(geo)}, Запросов: {len(phrases)}, Месяцев: {len(trend)}, Целей: {len(goals)}")

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    sheets = {
        "Сводка": summary,
        "По URL": visits,
        "Длина сессий": sessions,
        "Источники": sources,
        "Устройства": devices,
        "География": geo,
        "Запросы": phrases,
        "По месяцам": trend,
        "Цели": goals,
    }
    metadata = client.export_metadata()
    sheets["Параметры"] = metadata["api_calls"]
    to_excel(sheets, output_path)
    output_path.with_suffix(".json").write_text(json.dumps({
        "counter_id": counter_id, "metadata": metadata, "sheets": sheets,
        "limitations": ["Строки разрезов ограничены; это не полный дамп счётчика.",
            "По URL — визиты по посадочным адресам, не время на каждой посещённой странице.",
            "Достижения всех целей не равны заявкам или продажам.",
            "Sampling хранится отдельно для каждого ответа; пагинация не отменяет sampling.",
            "Совместный рост органики и целей не доказывает причинный эффект SEO.",
            "Текущий месяц в тренде обрезан концом выбранного периода."]
    },ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"[OK] Результат сохранён: {output_path}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8",errors="replace")
    sys.stderr.reconfigure(encoding="utf-8",errors="replace")
    try:
        main()
    except (RuntimeError,requests.RequestException,ValueError,TypeError) as error:
        print("[ERROR] "+type(error).__name__+": экспорт не завершён; секреты и сырой HTTP-ответ не выводятся.")
        sys.exit(1)
