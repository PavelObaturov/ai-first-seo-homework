> Текущее состояние 24.11.2026: GA4 подключён на чтение, первый ограниченный отчёт проверен.
> Текущие параметры запуска и отличия: [LOCAL_ADAPTATIONS.md](LOCAL_ADAPTATIONS.md).
> Авторские инструкции ниже сохранены для происхождения; старый запуск без --host/--output заменён.

# Скилл: Выгрузка Google Analytics 4

## Описание
Выгружает из GA4 (Data API v1beta) все ключевые отчёты в один Excel — каждый отчёт отдельной вкладкой.

Вкладки: **Сводка** (итоги периода + доля органики), **Динамика** (по дням), **Каналы**,
**Источники**, **Страницы**, **Входные страницы**, **Органика** (входные страницы
органического трафика — для SEO), **События**, **Устройства**, **География**,
**Запросы (GSC)** — если у ресурса есть «пара» в Search Console.

### Связка с GSC
GA4 не отдаёт поисковые запросы (у Google они живут в Search Console). Скилл закрывает
эту дыру сам: берёт хосты ресурса из GA4, ищет их среди сайтов в GSC (креденшалы из
`configs/gsc/`) и при совпадении добавляет вкладку «Запросы (GSC)» + строки в сводку
(клики из Google, топ-запрос). Связку можно задать вручную: `--site sc-domain:site.ru`,
креденшалы GSC переопределить: `--gsc-config <папка>`. Пары нет — вкладка пропускается,
отчёт не страдает.

## 🎥 Видео-инструкция
[Смотреть видео-разбор урока](https://activate.infoprotector.com/play/?video=ad0b225b-a882-4ae9-96fe-dc5b0c6fb4df)

## Установка
```bash
pip install pandas openpyxl google-api-python-client google-auth google-auth-oauthlib
```

## Настройка доступа с нуля (Google Cloud)
Если нет ни проекта, ни OAuth-клиента, ни токенов — весь путь по шагам.

**Шаг 0. Доступ к ресурсу GA4.** В [Google Analytics](https://analytics.google.com) убедись,
что аккаунт имеет доступ к нужному счётчику: **Администратор → Управление доступом к ресурсу**.
Нет доступа — владелец добавляет твою почту.

**Шаг 1. Проект в Google Cloud.** [console.cloud.google.com](https://console.cloud.google.com) →
селектор проекта → [New Project](https://console.cloud.google.com/projectcreate) → создать и **выбрать**.

**Шаг 2. Включить два API** (кнопка Enable):
- Google Analytics **Data API** — отчёты: <https://console.cloud.google.com/apis/library/analyticsdata.googleapis.com>
- Google Analytics **Admin API** — список ресурсов (`--list-properties`): <https://console.cloud.google.com/apis/library/analyticsadmin.googleapis.com>

**Шаг 3. Экран согласия** — [OAuth consent screen](https://console.cloud.google.com/apis/credentials/consent):
User Type **External** → имя/почта → scope `https://www.googleapis.com/auth/analytics.readonly` →
в **Test users** добавить свою почту (без этого доступ не дадут). Публиковать не нужно, режим Testing работает.

**Шаг 4. OAuth-клиент** — [Credentials](https://console.cloud.google.com/apis/credentials) →
**Create credentials → OAuth client ID** → Application type **Desktop app** → Create →
**Download JSON** → сохранить как `configs/ga4/client_secret.json`
*(или переиспользовать `configs/gsc/client_secret.json` — скилл подхватит сам)*.

**Шаг 5. Авторизоваться** — `python authorize.py`. Откроется браузер: выбрать аккаунт →
«Доступ не подтверждён» → **Дополнительно → Перейти (небезопасно)** (норма для Testing) → **Разрешить**.
Итог: `configs/ga4/token.json` (с `refresh_token`, обновляется сам — браузер больше не нужен).

**Шаг 6. Проверка** — `python run.py --list-properties` (выведет ресурсы GA4 и их числовые ID).

> Альтернатива без браузера — **Service Account**:
> [создать](https://console.cloud.google.com/iam-admin/serviceaccounts) → скачать ключ в
> `configs/ga4/service_account.json` → его email добавить в GA4 (**Администратор → Управление
> доступом к ресурсу**, роль «Читатель»). Тогда `authorize.py` не нужен.

## Авторизация
Креденшалы лежат в `configs/ga4/` (в Git не коммитим). Два варианта:
- `token.json` — OAuth-токен пользователя: `python authorize.py` (берёт `client_secret.json`
  из `configs/ga4/`, а если его нет — переиспользует из `configs/gsc/`)
- `service_account.json` — Service Account (его email добавить в пользователи ресурса GA4:
  Администратор → Управление доступом к ресурсу)

В Google Cloud проекте должны быть включены **Google Analytics Data API**
и **Google Analytics Admin API** (второй — для `--list-properties`).

Проверить доступные ресурсы:
```bash
python run.py --list-properties
```

## Запуск
```bash
# ID ресурса — из --list-properties; мок-режима нет: без token.json ошибка на старте
python run.py --property 123456 --start 2026-06-01 --end 2026-06-30
```

## Выход
`data/ga4/<алиас>.xlsx` — алиас строится из названия ресурса GA4
(переопределяется флагом `--alias`, путь целиком — флагом `--output`).

Доли (engagementRate, bounceRate) отображаются процентами.

## Нюансы данных GA4
- `activeUsers` нельзя суммировать по дням «в лоб» (один человек в двух днях считается дважды) —
  в сводке это сумма по дням, для точного числа уникальных пользователей за период смотри GA4.
- `keyEvents` — это бывшие `conversions` (Google переименовал в 2024).
- Данные за вчера-сегодня могут быть неполными: GA4 обрабатывает события до 48 часов.
- API не отдаёт данные старше даты создания ресурса; ретеншн сырых данных настраивается в GA4
  (по умолчанию 2 или 14 месяцев), но агрегированные отчёты доступны за всё время.

## Структура
- `run.py` — оркестратор: аргументы, сводный лист, алиас ресурса для имени файла
- `ga4_client.py` — авторизация, 9 отчётов runReport с пагинацией, список ресурсов (Admin API)
- `exporter.py` — Excel: вкладка на отчёт, шапка, автоширина, процентные форматы
- `authorize.py` — одноразовая OAuth-авторизация (создаёт token.json)
