# Скилл: Съём позиций

Рабочая копия подготовлена 23.11.2026. Сначала см. `LOCAL_ADAPTATIONS.md`:
в неё внесены исправления сохранения отчётов, ошибок, кэша и определения города.
13 проверок без сети пройдены; настоящий XMLRiver ещё не подключён.

## Описание
Проверяет позиции сайта в Google и Яндекс по списку ключевых слов через XMLRiver API.

Поддерживает указание региона как числовым кодом (`--region`), так и названием города (`--city "Ростов на дону"`).

📹 Видео-инструкция по работе со скиллом: https://activate.infoprotector.com/online/?url=protection.infoprotector.com/file/1e1e7b8a-9e9e-4f9f-bc90-be04f5c6454e/selcdn

## Установка
```bash
pip install -r requirements.txt
```

Или вручную:
```bash
pip install requests pandas tqdm openpyxl python-dotenv
```

## Настройка
Скопируйте шаблон конфига и добавьте ключи XMLRiver:
```bash
cp config.env.example config.env
```

Отредактируйте `config.env`:
```env
XMLRIVER_USER_ID=your_user_id
XMLRIVER_API_KEY=your_api_key
```

## Запуск

### По названию города
```bash
# Яндекс — Москва
python run.py --input data/keywords_example.xlsx --domain example.com --city "Москва" --engine yandex

# Яндекс — Ростов-на-Дону
python run.py --input data/keywords_example.xlsx --domain example.com --city "Ростов на дону" --engine yandex

# Обе ПС (--engine both) + конкуренты для одного города
python run.py --input data/keywords_example.xlsx --domain example.com --city "Ростов на дону" --engine both --competitors
```

### По коду региона
```bash
# Яндекс, регион 213 (Москва); мок-режима нет: без ключей XMLRiver ошибка на старте
python run.py --input data/keywords_example.xlsx --domain example.com --engine yandex

# Реальный API — Google
python run.py --input data/keywords_example.xlsx --domain example.com --engine google

# Реальный API — Яндекс, Ростов-на-Дону (id=39)
python run.py --input data/keywords_example.xlsx --domain example.com --engine yandex --region 39
```

### Дополнительные параметры
```bash
# Количество потоков (по умолчанию 8)
python run.py --input data/keywords_example.xlsx --domain example.com --engine yandex --threads 4

# Конкуренты по обеим ПС (--engine both)
python run.py --input data/keywords_example.xlsx --domain example.com --engine both --competitors

# Конкуренты только по Google, ТОП-20
python run.py --input data/keywords_example.xlsx --domain example.com --engine google --competitors --top-n 20
```

## Как работает `--city`

1. Для **Яндекса** скилл ищет город в `knowledge_base/yandex_regions.csv` и берёт его `id`.
2. Для **Google** скилл ищет город в `knowledge_base/google_geo.csv` (страны СНГ) и определяет `loc` (город) + `country` (страна XMLRiver через `google_countries.csv`, напр. Минск → BY/`2112`). Если город не найден (напр. «Москва» — из-за транслита) — берётся дефолт Москва/Россия (`loc=1011969`, `country=2643`).

Если по названию найдено несколько регионов, скилл выведет список и попросит уточнить название или использовать `--region`.

## Выход
Имя по умолчанию: **`data/<домен>_<ДД.ММ.ГГГГ>.xlsx`** (переопределяется `--output`) — прогоны разных доменов/дат не затирают друг друга.

**Конкуренты собираются по умолчанию** (из того же SERP, без доп. запросов). Листы:
- `positions_<engine>` — позиции домена; `position`: **>0** — позиция, **0** — не найден, **-1** — запрос не удался
- `competitors_<engine>` — ТОП-N конкурентов (`url_1…url_N`)
- `--engine both` → 4 листа; `--engine google` → 2 листа (только Google)
- `--no-competitors` + один движок → один плоский лист (`keyword, position, url, date`)

`data/cache.json` — кэш **SERP** (переиспользуется для любых доменов).

## Структура
- `run.py` — оркестратор
- `fetcher.py` — запросы к API через `ThreadPoolExecutor` с ретраями
- `cache.py` — кэширование в JSON (TTL 24ч)
- `validate_input.py` — проверка входного Excel
- `region_resolver.py` — разрешение названий городов в коды регионов
- `knowledge_base/` — справочники регионов для Яндекса и Google

## Особенности
- **Многопоточность**: по умолчанию 8 потоков, настраивается через `--threads`.
- **Ретраи**: автоматические повторные попытки при временных ошибках XMLRiver.
- **HTTPS**: используются безопасные эндпоинты XMLRiver.
- **Нормализация домена**: поддерживает `example.com`, `www.example.com`, `https://www.example.com/`.
- **Кэш**: кэшируется SERP (список URL), ключ `serp_<keyword>_<гео>_<engine>` — **без домена**, поэтому переиспользуется для любых доменов и для конкурентов. Ошибки в кэш не попадают.
- **Регионы по названию**: `--city` для Яндекса — точно; для Google — по справочнику стран СНГ (город → страна XMLRiver, напр. Минск → BY/2112), Москва падает в дефолт (RU/2643). `position=-1` — запрос не удался (в отличие от 0 = не найден).
