> Текущее состояние 24.11.2026: GA4 подключён на чтение, первый ограниченный отчёт проверен.
> Текущие параметры запуска и отличия: [LOCAL_ADAPTATIONS.md](LOCAL_ADAPTATIONS.md).
> Авторские инструкции ниже сохранены для происхождения; старый запуск без --host/--output заменён.

# Скилл: Выгрузка Google Analytics 4

## Назначение
Выгружает из GA4 все ключевые отчёты (трафик, источники, страницы, события, конверсии)
в один Excel — каждый отчёт отдельной вкладкой. Отдельная вкладка «Органика» — для SEO-анализа.

## Архитектура
- `run.py` — оркестратор. Аргументы, сводный лист, алиас ресурса в имени файла.
- `ga4_client.py` — авторизация (OAuth token.json или Service Account),
  отчёты `properties.runReport` (Data API v1beta) с пагинацией,
  `accountSummaries.list` (Admin API v1beta) для списка ресурсов.
- `exporter.py` — Excel: вкладка на отчёт, форматирование, процентные доли.
- `authorize.py` — одноразовая OAuth-авторизация (client_secret.json → token.json),
  умеет переиспользовать client_secret из configs/gsc/.

## Конфигурация
`configs/ga4/` — креденшалы (`token.json` или `service_account.json`), в Git не попадают.
В Google Cloud включить: Google Analytics Data API + Google Analytics Admin API.

## Запуск
```bash
python run.py --property 123456 --start 2026-06-01 --end 2026-06-30
python run.py --list-properties   # доступные ресурсы GA4 и их ID
```

## Аргументы
- `--property` — числовой ID ресурса GA4 (из `--list-properties`)
- `--start` / `--end` — период (YYYY-MM-DD)
- `--alias` — алиас для имени файла (по умолчанию — из названия ресурса)
- `--output` — путь к Excel (по умолчанию `data/ga4/<алиас>.xlsx`)
- `--site` — ресурс GSC для вкладки запросов (по умолчанию — авто-поиск по хостам GA4)
- `--gsc-config` — папка с креденшалами GSC (по умолчанию `configs/gsc`)
- `--limit` — ограничить число строк на отчёт
- `--list-properties` — список доступных ресурсов

## Выходные данные
`data/ga4/<алиас>.xlsx`, вкладки:

| Вкладка | dimensions | metrics |
|---|---|---|
| Сводка | итоги периода | показатель, значение |
| Динамика | date | sessions, activeUsers, newUsers, screenPageViews, keyEvents |
| Каналы | sessionDefaultChannelGroup | sessions, activeUsers, keyEvents, engagementRate |
| Источники | sessionSource, sessionMedium | sessions, activeUsers, keyEvents |
| Страницы | pagePath | screenPageViews, activeUsers, averageSessionDuration |
| Входные страницы | landingPage | sessions, activeUsers, keyEvents, bounceRate |
| Органика | landingPage (фильтр Organic Search) | sessions, activeUsers, keyEvents |
| События | eventName | eventCount, activeUsers |
| Устройства | deviceCategory | sessions, activeUsers, engagementRate |
| География | country | sessions, activeUsers |
| Запросы (GSC) | query (из Search Console, если найдена пара) | clicks, impressions, ctr, position |

## Зависимости
google-api-python-client, google-auth, google-auth-oauthlib, pandas, openpyxl
(те же, что у скилла gsc — новых нет)

## API
GA4 Data API v1beta: `properties.runReport` (limit до 250 000 + offset).
GA4 Admin API v1beta: `accountSummaries.list`.
Упавший отчёт не роняет выгрузку — вкладка остаётся пустой.
