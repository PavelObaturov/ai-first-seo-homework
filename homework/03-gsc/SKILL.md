# Скилл: Выгрузка Google Search Console

> Рабочая адаптация ДЗ 23.11.2026. Сначала читать `LOCAL_ADAPTATIONS.md` и `README.md`.
> API-доступ подтверждён 23.11.2026: первая выгрузка vorota-vam.ru за 28 дней получена
> и сверена с JSON/кабинетом. 19 проверок без сети пройдены. `--links` в нашей сборке отложен
> и останавливается до запуска браузера. Код Chrome/CDP ниже — описание исходника
> курса, его нельзя принимать за выполненную или разрешённую здесь автоматизацию.
> Доступ только `webmasters.readonly`. Ошибки и пустые ответы разделены; итоги периода
> запрашиваются отдельно от ограниченных разрезов. Наш файл содержит 10 листов
> (добавлен «Статус выгрузки») и JSON рядом. Подготовка не означает подключение.

## Назначение
Два режима:
- **Эффективность** — все отчёты, доступные через Search Console API, в один Excel, каждый
  отчёт отдельной вкладкой.
- **Ссылки** (`--links`) — отчёт «Ссылки» из интерфейса GSC: целевые страницы, ссылающиеся
  сайты, тексты ссылок. API его не отдаёт, скилл забирает его через Chrome с входом в Google.

## Архитектура
- `run.py` — оркестратор. Аргументы, сводный лист, алиас домена в имени файла,
  поиск ресурса по голому домену для `--links`.
- `gsc_client.py` — авторизация (OAuth token.json или Service Account), отчёты
  `searchanalytics.query` во всех разрезах + `sitemaps.list`, пагинация.
- `exporter.py` — Excel: вкладка на отчёт, форматирование, цветовая индикация CTR.
- `links_export.py` — отчёт «Ссылки»: поднимает Chrome с портом отладки и профилем
  `configs/gsc/chrome-profile`, подключает Playwright (`connect_over_cdp`), ждёт вход в Google,
  берёт со страницы токен сессии и скачивает три таблицы через адрес экспорта GSC.
- `authorize.py` — одноразовая OAuth-авторизация (client_secret.json → token.json).

## Конфигурация
`configs/gsc/` — креденшалы (`token.json` или `service_account.json`) и профиль Chrome
`chrome-profile/` с входом в Google для `--links`. В Git не попадают.

## Запуск
```bash
python run.py --site https://site.ru/ --start 2026-06-01 --end 2026-06-30
python run.py --list-sites                        # показать доступные ресурсы
python run.py --site sc-domain:site.ru --links    # ссылки из интерфейса GSC
python run.py --site site.ru --links              # голый домен: ресурс ищется через API
```
Мок-режима нет: без креденшалов API-режимы останавливаются с `[ERROR]`, без входа в Google —
режим ссылок.

## Аргументы
- `--site` — ресурс в GSC: `sc-domain:site.ru` или `https://site.ru/`; для `--links` можно голый домен
- `--start` / `--end` — период (YYYY-MM-DD), только для эффективности
- `--output` — путь к Excel (по умолчанию `data/gsc/<алиас-домена>.xlsx` или `<алиас>-links.xlsx`)
- `--limit` — ограничить число строк на отчёт эффективности
- `--list-sites` — список доступных сайтов
- `--links` — выгрузить отчёт «Ссылки» из интерфейса GSC
- `--cdp-port` — порт отладки Chrome для `--links` (по умолчанию 9333)

## Выходные данные
Эффективность — `data/gsc/<алиас-домена>.xlsx` (например `example-com.xlsx`), вкладки:

| Вкладка | Разрез | Колонки |
|---|---|---|
| Сводка | итоги периода | показатель, значение |
| Запросы | query | clicks, impressions, ctr, position |
| Страницы | page | clicks, impressions, ctr, position |
| Запрос+Страница | query+page | clicks, impressions, ctr, position |
| Динамика | date | clicks, impressions, ctr, position |
| Устройства | device | clicks, impressions, ctr, position |
| Страны | country | clicks, impressions, ctr, position |
| Вид в выдаче | searchAppearance | clicks, impressions, ctr, position |
| Sitemaps | карты сайта | path, type, даты, urls_submitted, errors, warnings |

Цветовая индикация CTR: зелёный > 3%, жёлтый 1-3%, красный < 1%.

Ссылки — `data/gsc/<алиас>-links.xlsx`:

| Вкладка | Таблица GSC (`type`) | Колонки |
|---|---|---|
| Сводка | — | ресурс, дата, строк в каждой таблице (или «в GSC нет данных» / «не выгружено»), папка сырых файлов |
| Целевые страницы | Top target pages (`EXTERNAL`) | Страница назначения, Входящие ссылки, Сайты со ссылками на ресурс |
| Ссылающиеся сайты | Top linking sites (`DOMAIN`) | Сайт, Страницы со ссылками на ресурс, Страницы назначения |
| Тексты ссылок | Top linking text (`ANCHOR_TEXT`) | Рейтинг, Текст ссылки |

Сырые файлы Google — `data/gsc-links/<алиас>/<домен>_external.xlsx`, `_domain.xlsx`,
`_anchor_text.xlsx`. Домен в имени нужен скиллу weak-pages (модуль 3): по нему он находит выгрузки.

Это выборка GSC, не полный список бэклинков. Пар «донор → целевая страница» в этих таблицах
нет: либо цели, либо доноры. Внутренние ссылки не выгружаются.

## Зависимости
google-api-python-client, google-auth, google-auth-oauthlib, pandas, openpyxl, playwright, requests.
Для `--links` — установленный Google Chrome (`playwright install` не нужен).

## API
Search Console API v1: `searchanalytics.query` (rowLimit 25000 + startRow),
`sites.list`, `sitemaps.list`. Упавший отчёт не роняет выгрузку — вкладка остаётся пустой.

Ссылки — не API, а адрес экспорта интерфейса GSC:
`https://search.google.com/search-console/export/links?resource_id=…&type=EXTERNAL|DOMAIN|ANCHOR_TEXT&target&domain&request_type=4&at=<токен>`.
`request_type=4` — Excel, `at` — XSRF-токен страницы (`WIZ_global_data.SNlM0e`), без него ответ 400.
Запрос идёт изнутри открытой страницы GSC (`fetch` с куками сессии). Кнопку «Экспортировать»
скилл не нажимает: через автоматизацию она срабатывает через раз.
