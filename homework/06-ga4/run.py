"""Bounded read-only GA4 export; original course files remain separate."""
import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys

import ga4_client as client
from exporter import to_excel

BASE = Path(__file__).resolve().parents[2]
CONFIG_DIR = BASE / 'configs' / 'ga4'


def load_gsc_snapshot(path, site, start, end, limit):
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not site or data.get('site') != site:
        raise client.GA4Error('Saved GSC property does not match --site')
    if (data.get('start_date'), data.get('end_date')) != (start, end):
        raise client.GA4Error('Saved GSC date range differs from GA4 range')
    if not data.get('complete_run'):
        raise client.GA4Error('Saved GSC run was incomplete')
    rows = data.get('reports', {}).get('Запросы')
    if not isinstance(rows, list):
        raise client.GA4Error('Saved GSC queries are missing')
    return rows[:limit], {'file': str(Path(path).resolve()), 'site': site,
        'date_timezone': data.get('date_timezone'), 'rows_available': len(rows),
        'rows_used': min(limit, len(rows)), 'query_breakdown_limited': True,
        'network_requests': 0}


def build_summary(reports, property_id, start, end, totals):
    period = totals.get('period') or {}
    organic = totals.get('organic') or {}
    sessions = period.get('sessions')
    organic_sessions = organic.get('sessions')
    share = organic_sessions / sessions if sessions and organic_sessions is not None else None
    rows = [
        {'Показатель': 'Ресурс GA4', 'Значение': f'properties/{property_id}'},
        {'Показатель': 'Период', 'Значение': f'{start} — {end}'},
        {'Показатель': 'Сессии за период', 'Значение': sessions},
        {'Показатель': 'Активные пользователи за период', 'Значение': period.get('activeUsers')},
        {'Показатель': 'Просмотры страниц', 'Значение': period.get('screenPageViews')},
        {'Показатель': 'Ключевые события (не число заявок)', 'Значение': period.get('keyEvents')},
        {'Показатель': 'Сессии Organic Search', 'Значение': organic_sessions},
        {'Показатель': 'Доля Organic Search', 'Значение': share},
        {'Показатель': 'Основание итогов', 'Значение': 'Отдельные агрегаты API; пользователи по дням не суммируются'},
    ]
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description='Ограниченная выгрузка GA4 только на чтение')
    parser.add_argument('--property', help='Числовой ID ресурса GA4')
    parser.add_argument('--start')
    parser.add_argument('--end')
    parser.add_argument('--host', action='append', help='Ожидаемый точный хост; можно повторить')
    parser.add_argument('--limit', type=int, default=100)
    parser.add_argument('--output', help='Новый файл .xlsx; рядом сохраняется .json')
    parser.add_argument('--gsc-snapshot', help='Готовый JSON GSC того же периода; без нового API-запроса')
    parser.add_argument('--site', help='Ресурс GSC, обязательный с --gsc-snapshot')
    parser.add_argument('--list-properties', action='store_true')
    args = parser.parse_args(argv)
    if args.list_properties:
        try:
            for pid, account, name in client.list_properties(CONFIG_DIR):
                print(f'{pid}  {account} / {name}')
            return 0
        except Exception as error:
            print(f'[ERROR] Список ресурсов недоступен ({type(error).__name__})')
            return 1
    if not args.property or not args.property.isdigit() or not args.host:
        parser.error('нужны числовой --property и хотя бы один --host')
    try:
        start, end = date.fromisoformat(args.start or ''), date.fromisoformat(args.end or '')
    except ValueError:
        parser.error('нужны даты --start и --end в формате YYYY-MM-DD')
    if end < start or end > date.today() or (end-start).days >= 366:
        parser.error('период должен идти по порядку, не включать будущее и быть не длиннее 366 дней')
    if not 1 <= args.limit <= 10000:
        parser.error('--limit должен быть от 1 до 10000')
    if not args.output or Path(args.output).suffix.lower() != '.xlsx':
        parser.error('нужен явный --output с расширением .xlsx')
    output = Path(args.output)
    raw_path = output.with_suffix('.json')
    failure_path = output.with_name(output.stem + '_failure.json')
    if any(p.exists() for p in (output, raw_path, failure_path)):
        print('[ERROR] Результат уже существует. Укажите новое имя.')
        return 1
    try:
        client.configure([h.lower() for h in args.host])
        gsc_rows, gsc_meta = None, None
        if args.gsc_snapshot:
            gsc_rows, gsc_meta = load_gsc_snapshot(args.gsc_snapshot, args.site,
                                                  args.start, args.end, args.limit)
        reports = client.get_all_reports(args.property, args.start, args.end,
                                         CONFIG_DIR, args.limit)
        metadata = client.export_metadata()
        if gsc_rows is not None:
            reports['Запросы (GSC)'] = gsc_rows
        sheets = {'Сводка': build_summary(reports, args.property, args.start, args.end,
                                          metadata['period_totals']), **reports}
        sheets['Статус отчётов'] = [dict(Отчёт=name, **state)
                                  for name, state in metadata['report_status'].items()]
        warnings = [
            'Ограниченные разрезы не заменяют полный аудит и не суммируются в итоги периода.',
            'Пустой отчёт, ошибка, ограничение строк и скрытие данных различаются в статусах.',
            'hostName-фильтр ограничивает события выбранных хостов; сессионные метрики трактуются с учётом этой области.',
            'Ключевые события зависят от настройки GA4 и не равны подтверждённым заявкам или продажам.',
            'Даты GA4 используют часовой пояс ресурса из metadata; GSC — America/Los_Angeles.',
            'Данные GSC и GA4 не соединяются на уровне запроса и конверсии.',
            'Настройки потоков, событий, доступа к сайту и счётчика не изменялись.',
        ]
        sheets['Ограничения'] = [{'Ограничение': v} for v in warnings]
        payload = {'property': args.property, 'start_date': args.start, 'end_date': args.end,
            'created_at': datetime.now(timezone.utc).isoformat(), 'limit': args.limit,
            'metadata': metadata, 'gsc_snapshot': gsc_meta, 'reports': sheets,
            'limitations': warnings, 'complete_run': all(
                r['status'] != 'error' for r in metadata['report_status'].values())}
        output.parent.mkdir(parents=True, exist_ok=True)
        client.save_private_json(raw_path, json.dumps(payload, ensure_ascii=False, indent=2))
        schemas = {name: dims+metrics for name, dims, metrics, channel in client.REPORTS}
        to_excel(sheets, output, schemas=schemas)
        print(f'[OK] {output}; API requests: {len(metadata["requests"])}')
        return 0 if payload['complete_run'] else 1
    except Exception as error:
        # A provider error is not an empty successful report; do not print raw credentials/body.
        client.save_private_json(failure_path, json.dumps({
            'property': args.property, 'error_type': type(error).__name__,
            'metadata': client.export_metadata(), 'complete_run': False}, ensure_ascii=False, indent=2))
        print(f'[ERROR] Выгрузка не завершена ({type(error).__name__}); сохранена точка отказа.')
        return 1


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
