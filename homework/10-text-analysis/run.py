#!/usr/bin/env python3
"""
Скилл: Текстовый анализ. Два режима.

  phrases   — одиночная проверка: список фраз + URL → какие фразы есть в тексте
              страницы (по леммам и целым словам). Источник текста — сама страница.
                --keywords list.txt|.xlsx  --url https://site.ru/page

  semantics — семантика по URL: какие поисковые запросы ведут на страницу,
              ОТДЕЛЬНО из Яндекса и отдельно из Google. Источник — вебмастера
              своего подтверждённого сайта (GSC + Яндекс.Вебмастер). Два листа.
                --url https://site.ru/page  --site <GSC property>  --host <Яндекс host-id>

  ngrams    — n-граммный анализ по зонам документа: из фраз строятся
              уни-/би-/триграммы лемм, вхождения считаются отдельно в Title,
              Description, H1, H2, H3, анкорах и тексте.
                --keywords list.txt|.xlsx  --url https://site.ru/page

  gap       — «разрыв спроса и текста»: семантика из вебмастеров → топ запросов
              по показам → проверка каждого в тексте и в Title/H1/H2. Итог —
              список запросов со спросом, которых нет на странице.
                --url https://site.ru/page  --site <GSC property>  --host <Яндекс host-id>
"""
import argparse
from pathlib import Path
from datetime import datetime
import hashlib
import json
import sys

if sys.platform == 'win32':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')

from exporter import (save_coverage_report, save_semantics_report,
                      save_ngram_report, save_gap_report)


def load_keywords(path: Path) -> list[str]:
    """Список фраз из TXT (по строкам) или XLSX (первый столбец, шапка пропускается)."""
    if path.suffix.lower() == ".xlsx":
        import openpyxl
        ws = openpyxl.load_workbook(path).active
        return [row[0].value for row in ws.iter_rows(min_row=2) if row[0].value]
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
    if lines and lines[0].lower() in ("keyword", "phrase", "фраза", "запрос"):
        lines = lines[1:]
    return lines


def main():
    ap = argparse.ArgumentParser(description="Текстовый анализ (фразы / семантика по URL)")
    ap.add_argument("--mode", choices=["phrases", "semantics", "ngrams", "gap"], required=True)
    ap.add_argument("--url", help="URL страницы (оба режима)")
    ap.add_argument('--html-file',help='Сохранённый HTML краулера; текущие локальные режимы не обращаются к сети')
    ap.add_argument("--keywords", help="TXT/XLSX со списком фраз (для phrases)")
    ap.add_argument("--site", help="GSC property https://www.site.ru/ (для semantics, Google)")
    ap.add_argument("--host", help="Яндекс host-id https:site.ru:443 (для semantics, Яндекс)")
    ap.add_argument("--months", type=int, default=6, help="Глубина истории запросов, мес.")
    ap.add_argument("--top", type=int, default=30,
                    help="Сколько топ-запросов каждого источника проверять (для gap)")
    ap.add_argument("--clean", action="store_true",
                    help="Считать только основной текст, без сквозных блоков "
                         "(меню/шапка/футер); по умолчанию — вся страница")
    ap.add_argument("--min-freq", type=int, default=2,
                    help="Порог частоты для словарей n-грамм страницы (для ngrams)")
    ap.add_argument("--strict", action="store_true",
                    help="Точное вхождение фраз со стоп-словами; по умолчанию "
                         "стоп-слова отбрасываются («купить утеплитель уфа» = "
                         "«купить утеплитель в уфе»)")
    ap.add_argument("--output", default=None, help="Новый путь к Excel-отчёту")
    args = ap.parse_args()
    if args.mode in ('semantics','gap'):
        ap.error('Режимы с поисковыми панелями пока отложены: нужны доступы, отдельная проверка API и учёт ошибок источников.')
    if not args.html_file or not Path(args.html_file).is_file():
        ap.error('Для локальной практики требуется --html-file с сохранённой страницей краулера.')
    if not args.keywords or not Path(args.keywords).is_file():
        ap.error('Требуется существующий файл фраз --keywords.')
    if args.min_freq<1:
        ap.error('--min-freq должен быть положительным.')
    args.output=args.output or str(Path(__file__).resolve().parent/'data'/f'{args.mode}_{datetime.now():%Y-%m-%d_%H-%M-%S_%f}.xlsx')
    if Path(args.output).exists() or Path(args.output).with_suffix('.json').exists():
        ap.error('Выходной файл уже существует; выберите новое имя.')
    html_path=Path(args.html_file)
    local_html=html_path.read_text(encoding='utf-8')
    provenance={'url':args.url,'html_file':str(html_path.resolve()),
                'html_sha256':hashlib.sha256(html_path.read_bytes()).hexdigest(),
                'keywords_file':str(Path(args.keywords).resolve()),
                'mode':args.mode,'clean':args.clean,'strict':args.strict,
                'network_requests':0}

    if args.mode == "phrases":
        if not args.url or not args.keywords:
            ap.error("--mode phrases требует --url и --keywords")
        from fetcher import html_to_text
        from semantic import check_keywords_in_text
        print(f"-> Загрузка текста: {args.url}")
        text = html_to_text(local_html, clean=args.clean)
        if not text:
            raise SystemExit("Не удалось получить текст страницы")
        keywords = load_keywords(Path(args.keywords))
        print(f"-> Проверяю {len(keywords)} фраз(ы) по леммам"
              + (" [strict]" if args.strict else " (без стоп-слов)"))
        results = check_keywords_in_text(text, keywords, strip_stop=not args.strict)
        found = sum(1 for r in results if r["found"])
        print(f"   найдено в тексте: {found} / {len(results)}")
        save_coverage_report(results, Path(args.output))
        provenance['results']=results

    elif args.mode == "semantics":
        if not args.url or (not args.site and not args.host):
            ap.error("--mode semantics требует --url и хотя бы --site (Google) или --host (Яндекс)")
        import semantics_source as src
        google_rows, yandex_rows = [], []
        if args.site:
            print(f"-> Google (GSC): запросы для {args.url}")
            try:
                service = src.gsc_service()
                google_rows = src.gsc_queries(service, args.site, args.url, months=args.months)
                print(f"   Google: {len(google_rows)} запрос(ов)")
            except Exception as e:
                print(f"   [WARN] Google недоступен: {str(e)[:120]}")
        if args.host:
            print(f"-> Яндекс (Вебмастер): запросы для {args.url}")
            yandex_rows = src.yandex_queries(args.host, args.url)
            print(f"   Яндекс: {len(yandex_rows)} запрос(ов)")
        save_semantics_report(google_rows, yandex_rows, Path(args.output))

    elif args.mode == "ngrams":
        if not args.url or not args.keywords:
            ap.error("--mode ngrams требует --url и --keywords")
        from zones import extract_zones
        from ngrams import analyze_zones
        print(f"-> Загрузка страницы: {args.url}")
        html = local_html
        if not html:
            raise SystemExit("Не удалось загрузить страницу")
        zones = extract_zones(html, clean=args.clean)
        keywords = load_keywords(Path(args.keywords))
        print(f"-> N-граммный анализ: {len(keywords)} фраз(ы) + зоны документа"
              + (" [clean]" if args.clean else ""))
        report = analyze_zones(zones, keywords, min_freq=args.min_freq,
                               strict=args.strict)
        report["url"] = args.url
        print(f"   слов в тексте: {report['text_words']}, униграмм: {len(report['unigrams'])}, "
              f"биграмм: {len(report['bigrams'])}, триграмм: {len(report['trigrams'])}")
        print(f"   словари страницы: {len(report['dict_unigrams'])} / "
              f"{len(report['dict_bigrams'])} / {len(report['dict_trigrams'])} "
              f"n-грамм (частота >= {args.min_freq})")
        save_ngram_report(report, Path(args.output))
        provenance['report']=report

    elif args.mode == "gap":
        if not args.url or (not args.site and not args.host):
            ap.error("--mode gap требует --url и хотя бы --site (Google) или --host (Яндекс)")
        from gap import analyze_gap
        gap_rows, google_rows, yandex_rows = analyze_gap(
            args.url, site=args.site, host=args.host, months=args.months,
            top=args.top, clean=args.clean, strict=args.strict)
        save_gap_report(gap_rows, google_rows, yandex_rows, Path(args.output))

    Path(args.output).with_suffix('.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__ == "__main__":
    main()
