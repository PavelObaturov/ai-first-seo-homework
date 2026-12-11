"""Local GSC homework: API reports only, credentials never printed."""
import argparse
from datetime import date, datetime
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlparse

from gsc_client import GSCError, authenticate, get_all_reports, list_sites
from exporter import to_excel

BASE = Path(__file__).resolve().parents[2]
CONFIG_DIR = BASE / "configs" / "gsc"
OUT_DIR = BASE / "data" / "gsc"


def site_domain(site_url):
    return site_url.removeprefix("sc-domain:") if site_url.startswith("sc-domain:") else urlparse(site_url).hostname


def site_alias(site_url):
    return re.sub(r"[^a-z0-9-]+", "-", (site_domain(site_url) or "site").lower()).strip("-")


def validate_site(site):
    if site.startswith("sc-domain:"):
        domain = site.removeprefix("sc-domain:")
        if not domain or any(c in domain for c in "/?#:@ "):
            raise ValueError("Некорректный доменный ресурс GSC.")
    else:
        parsed = urlparse(site)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Передайте точный ресурс GSC: sc-domain:домен или https://домен/.")


def build_summary(reports, site_url, start, end, metadata=None):
    """Totals are an independent API query, never a sum of limited daily rows."""
    metadata = metadata or {}
    totals = metadata.get("totals")
    total_state = metadata.get("reports", {}).get("Итоги API", {}).get("status", "not_received")
    metrics = totals if total_state == "ok" else ({"clicks": 0, "impressions": 0} if total_state == "empty" else {})
    unavailable = "не получено"
    clicks, impressions = metrics.get("clicks"), metrics.get("impressions")
    rows = [
        {"Показатель": "Ресурс GSC", "Значение": site_url},
        {"Показатель": "Период (даты Google PT)", "Значение": f"{start} — {end}"},
        {"Показатель": "Тип / состояние данных", "Значение": "web / final"},
        {"Показатель": "Статус итогов API", "Значение": total_state},
        {"Показатель": "Клики за период", "Значение": clicks if clicks is not None else unavailable},
        {"Показатель": "Показы за период", "Значение": impressions if impressions is not None else unavailable},
        {"Показатель": "CTR за период", "Значение": f"{clicks / impressions * 100:.2f}%" if impressions else unavailable},
        {"Показатель": "Средняя позиция API", "Значение": metrics.get("position", unavailable)},
        {"Показатель": "Получено строк запросов", "Значение": len(reports.get("Запросы", []))},
        {"Показатель": "Получено строк страниц", "Значение": len(reports.get("Страницы", []))},
        {"Показатель": "Предел строк в разрезах", "Значение": metadata.get("limit") or "без локального предела"},
        {"Показатель": "Ограничение полноты", "Значение": "API возвращает доступные верхние строки; не все запросы и не весь индекс."},
        {"Показатель": "Пропуски дат", "Значение": "Google опускает дни без данных; пустые даты не дополнялись нулями."},
    ]
    for name, key in (("Запросы", "query"), ("Страницы", "page")):
        best = max(reports.get(name, []), key=lambda r: (r["clicks"], r["impressions"]), default=None)
        if best:
            rows.append({"Показатель": f"Лидер по кликам среди полученных строк: {name}", "Значение": best[key]})
    return rows


def status_rows(metadata):
    labels = {"ok": "получено", "empty": "корректный пустой ответ", "error": "ошибка, данные не получены"}
    return [{"Отчёт": name, "Статус": labels.get(info.get("status"), "не получено"),
             "Строк": info.get("rows") if info.get("status") != "error" else None,
             "Достигнут лимит": info.get("limit_reached"), "Причина": info.get("reason", "")}
            for name, info in metadata["reports"].items()]


def main():
    parser = argparse.ArgumentParser(description="GSC: чтение эффективности и Sitemaps")
    parser.add_argument("--site")
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--output", help="Новое имя XLSX; существующие файлы не перезаписываются")
    parser.add_argument("--limit", type=int, help="Предел строк каждого разреза на стороне API")
    parser.add_argument("--list-sites", action="store_true")
    parser.add_argument("--links", action="store_true", help="Отложен: экспорт ссылок выполняется отдельно из кабинета")
    parser.add_argument("--real", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--cdp-port", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.links:
        parser.error("Автоматизация Chrome из учебной заготовки здесь не запускается. "
                     "Таблицы ссылок можно выгрузить вручную из GSC и затем разобрать локально.")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit должен быть положительным.")
    output = None
    if not args.list_sites:
        if not (args.site and args.start and args.end):
            parser.error("Нужны --site, --start, --end или --list-sites.")
        try:
            validate_site(args.site)
            start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
            if start > end or end > date.today():
                raise ValueError("Проверьте порядок дат; дата конца не должна быть в будущем.")
        except ValueError as error:
            parser.error(str(error))
        output = Path(args.output) if args.output else OUT_DIR / f"{site_alias(args.site)}_{args.start}_{args.end}_{datetime.now():%Y%m%d_%H%M%S_%f}.xlsx"
        if output.suffix.lower() != ".xlsx":
            parser.error("Выберите файл .xlsx.")
        if output.exists() or output.with_suffix(".json").exists():
            parser.error("Результат уже существует; выберите новое имя.")
    try:
        if args.list_sites:
            for url, permission in list_sites(authenticate(CONFIG_DIR)):
                print(f"{url} ({permission})")
            return 0
        metadata = {"limit": args.limit}
        reports = get_all_reports(args.site, args.start, args.end, config_dir=CONFIG_DIR,
                                  limit=args.limit, metadata=metadata)
    except GSCError as error:
        print(f"[ERROR] {error}")
        return 1
    failures = [name for name, info in metadata["reports"].items() if info["status"] == "error"]
    if len(failures) == len(metadata["reports"]):
        print("[ERROR] Ни один отчёт не получен; успешный пустой файл не создаётся.")
        for name in failures:
            print(f"  {name}: {metadata['reports'][name]['reason']}")
        return 1
    sheets = {"Сводка": build_summary(reports, args.site, args.start, args.end, metadata),
              **reports, "Статус выгрузки": status_rows(metadata)}
    output.parent.mkdir(parents=True, exist_ok=True)
    to_excel(sheets, output)
    payload = {"site": args.site, "start_date": args.start, "end_date": args.end,
               "created_at": datetime.now().astimezone().isoformat(), "date_timezone": "America/Los_Angeles",
               "type": "web", "data_state": "final", "complete_run": not failures,
               "metadata": metadata, "reports": reports,
               "limitations": ["Google only; not Yandex statistics.", "Pagination does not guarantee all source rows.",
                 "Query anonymization and provider limits affect query breakdowns; missing dates are not fabricated.",
                 "Report errors differ from valid empty responses; the status sheet records both.",
                 "Not yet compared with GSC UI. CTR is a fraction, unlike Webmaster CTR percent values."]}
    output.with_suffix(".json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[{'PARTIAL' if failures else 'OK'}] {output}")
    return 2 if failures else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
