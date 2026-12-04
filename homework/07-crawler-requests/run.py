"""
Скилл: Краулер (requests)
Точка входа.
"""

import argparse
from pathlib import Path
from datetime import datetime
import sys

if sys.platform == 'win32':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')

from crawler import crawl
from exporter import to_excel
from seo import parse_xpath_args


def main():
    parser = argparse.ArgumentParser(description="Краулер сайта через requests")
    parser.add_argument("--domain", required=True, help="Домен для обхода")
    parser.add_argument("--start-url", default=None,
                        help="Стартовый URL (по умолчанию https://<домен>/)")
    parser.add_argument("--max-pages", default=10, type=int, help="Максимум страниц")
    parser.add_argument("--delay", default=1.0, type=float, help="Задержка между запросами (в каждом потоке)")
    parser.add_argument("--threads", default=1, type=int, help="Потоки (по умолчанию 1)")
    parser.add_argument("--retries", default=3, type=int,
                        help="Повторы на таймаут/сеть/5xx с паузой 2с,4с,6с (по умолчанию 3)")
    parser.add_argument("--rotate-ua", action="store_true",
                        help="Ротация User-Agent: случайный браузерный UA на каждый запрос")
    parser.add_argument("--proxy", default=None,
                        help="Прокси: http://user:pass@host:port (или PROXY в config.env)")
    parser.add_argument("--proxy-file", default=None,
                        help="Файл со списком прокси (по одному в строке) — ротация на каждый запрос")
    parser.add_argument("--xpath", action="append", default=None, metavar="ИМЯ=XPATH",
                        help="Кастомное извлечение: имя_колонки=//xpath (можно указывать несколько раз)")
    parser.add_argument("--respect-robots", action=argparse.BooleanOptionalAction, default=True,
                        help="Соблюдать robots.txt, включая стартовый URL (по умолчанию да)")
    parser.add_argument("--output", default=None, help="Новый путь к выходному Excel; существующий не перезаписывается")
    args = parser.parse_args()
    if args.max_pages<1 or args.threads<1 or args.retries<1 or args.delay<0:
        parser.error('Проверьте положительные лимиты и задержку.')
    output_path=Path(args.output) if args.output else Path(__file__).resolve().parent/'data'/f"crawl_{datetime.now():%Y-%m-%d_%H-%M-%S_%f}.xlsx"
    if output_path.exists():
        parser.error('Выходной файл уже существует. Выберите новое имя.')

    print(f"-> Обход сайта: {args.domain}")
    print(f"-> Максимум страниц: {args.max_pages} | потоков: {args.threads}")

    try:
        xpath_map=parse_xpath_args(args.xpath)
        results = crawl(
        domain=args.domain,
        max_pages=args.max_pages,
        delay=args.delay,
        threads=args.threads,
        rotate_ua=args.rotate_ua,
        proxy=args.proxy,
        proxy_file=args.proxy_file,
        xpath_map=xpath_map,
        retries=args.retries,
        respect_robots=args.respect_robots,
        start_url=args.start_url,
        )
    except (ValueError,RuntimeError) as error:
        print(f'[ERROR] {error}')
        return 1

    print(f"-> Обход завершён. Страниц: {len(results)}")

    # Сохранение
    if not results:
        print('[ERROR] Страницы не получены; пустой отчёт не создаётся.')
        return 1
    output_path.parent.mkdir(parents=True, exist_ok=True)
    to_excel(results, output_path)

    print(f"[OK] Результат сохранён: {output_path}")

    # Статистика
    if results:
        avg_title = sum(len(r.get("title", "")) for r in results) / len(results)
        print(f"\n=== Статистика ===")
        print(f"Всего страниц: {len(results)}")
        print(f"Средняя длина title: {avg_title:.0f} символов")
    return 1 if any(row.get('error') for row in results) else 0


if __name__ == "__main__":
    sys.exit(main())
