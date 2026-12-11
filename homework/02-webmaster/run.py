"""
Скилл: Выгрузка Яндекс.Вебмастер
Точка входа.

Запуск: python run.py --host-id https:example.com:443
        Токен и user_id — из configs/webmaster/.env (см. README.md).
        Мок-режима нет: без токена скилл останавливается с ошибкой.
"""

import argparse
from pathlib import Path
from datetime import datetime
import json
import sys
import requests

from webmaster_client import (
    get_popular_queries,
    get_query_daily,
    get_indexation_status,
    get_external_links,
    _fetch_query_analytics,
)
from exporter import to_excel

BASE = Path(__file__).resolve().parents[2]            # корень проекта
ENV_PATH = BASE / "configs" / "webmaster" / ".env"
DEFAULT_OUT = BASE / "data" / "webmaster" / "webmaster.xlsx"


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
    parser = argparse.ArgumentParser(description="Выгрузка Яндекс.Вебмастер")
    parser.add_argument("--host-id", required=True, help="ID хоста (https:example.com:443)")
    parser.add_argument("--token", default=None, help="OAuth-токен (по умолчанию — из .env)")
    parser.add_argument("--output", default=None, help="Новый путь к выходному Excel")
    # Старый флаг: API теперь всегда реальный, флаг принимается и ни на что не влияет
    parser.add_argument("--real", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--limit", type=int, default=None,
                        help="Максимум строк на лист и исходных запросов API (без флага — все доступные)")
    parser.add_argument("--query-fetch-limit", type=int, default=None,
                        help="Отдельный предел загрузки исходных запросов; по умолчанию равен --limit")
    args = parser.parse_args()
    if args.limit is not None and args.limit<1:
        parser.error('--limit должен быть положительным.')
    if args.query_fetch_limit is not None and args.query_fetch_limit < 1:
        parser.error('--query-fetch-limit должен быть положительным.')
    query_fetch_limit = args.query_fetch_limit if args.query_fetch_limit is not None else args.limit
    output_path=Path(args.output) if args.output else DEFAULT_OUT.with_name(f'webmaster_{datetime.now():%Y-%m-%d_%H-%M-%S_%f}.xlsx')
    if output_path.exists() or output_path.with_suffix('.json').exists():
        parser.error('Выходной файл уже существует; выберите новое имя.')

    env = load_env(ENV_PATH)
    token = args.token or env.get("YANDEX_WEBMASTER_TOKEN")
    user_id = env.get("YANDEX_WEBMASTER_USER_ID")

    if not token or not user_id:
        raise SystemExit(f"[ERROR] Заполни YANDEX_WEBMASTER_TOKEN и YANDEX_WEBMASTER_USER_ID в {ENV_PATH} "
                         "(см. README.md). Мок-режима нет: без токена скилл не запускается.")

    print(f"-> Выгрузка Вебмастер для {args.host_id}")

    metadata = {'queries': {}, 'indexation_samples': {}, 'link_samples': {}}
    try:
        raw=_fetch_query_analytics(args.host_id,token,user_id,limit=query_fetch_limit,
                                   metadata=metadata['queries'])
        queries = get_popular_queries(args.host_id, token, user_id, limit=args.limit, raw=raw)
        queries_daily = get_query_daily(args.host_id, token, user_id, limit=args.limit, raw=raw)
        indexation = get_indexation_status(args.host_id, token, user_id, limit=args.limit,
                                          metadata=metadata['indexation_samples'])
        links = get_external_links(args.host_id, token, user_id, limit=args.limit,
                                   metadata=metadata['link_samples'])
    except RuntimeError as error:
        print(f'[ERROR] {error}')
        return 1
    except requests.RequestException as error:
        print(f'[ERROR] Ошибка соединения/API: {type(error).__name__}. Отчёт не создан.')
        return 1

    print(f"-> Запросов: {len(queries)}")
    print(f"-> Запросов по дням: {len(queries_daily)}")
    print(f"-> Страниц в поиске: {len(indexation)}")
    print(f"-> Ссылок: {len(links)}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    dates = sorted({s['date'] for item in raw for s in item.get('statistics', [])})

    to_excel({"Запросы": queries, "Запросы по дням": queries_daily,
              "Индексация": indexation, "Ссылки": links}, output_path)
    print(f"[OK] Результат сохранён: {output_path}")
    output_path.with_suffix('.json').write_text(json.dumps({'host_id':args.host_id,
        'created_at':datetime.now().astimezone().isoformat(),
        'date_range':'provider_last_two_weeks_not_explicitly_selected',
        'observed_dates':{'min': dates[0] if dates else None, 'max': dates[-1] if dates else None,
                          'count':len(dates)},
        'device_type':'ALL','region_filter':None,'search_location':'WEB_LOCATION',
        'limit':args.limit,'query_fetch_limit':query_fetch_limit,'api_metadata':metadata,
        'raw_query_analytics':raw,
        'queries':queries,'daily':queries_daily,'indexation_samples':indexation,'link_samples':links,
        'limitations':['Search URLs and links are samples, not complete lists.',
            'Limited queries are the first provider records, not a guaranteed site-wide top by impressions.',
            'Daily rows may be truncated by --limit; full received daily values remain in raw_query_analytics.',
            'Dates are observed in the response; the reporting window is selected by the provider.',
            'Not yet compared with the Webmaster web interface.']},
        ensure_ascii=False,indent=2),encoding='utf-8')
    return 0


if __name__ == "__main__":
    if sys.platform=='win32':
        for stream in (sys.stdout,sys.stderr):
            if hasattr(stream,'reconfigure'):
                stream.reconfigure(encoding='utf-8',errors='replace')
    sys.exit(main())
