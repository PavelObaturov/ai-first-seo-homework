> Рабочая копия 24.11.2026: локальная подготовка, 12 тестов без сети. Drive пока не подключён.
> Изменяющие команды без --apply показывают только план. Текущие ограничения: [LOCAL_ADAPTATIONS.md](LOCAL_ADAPTATIONS.md).
> Авторский текст ниже сохранён; автоматический вход при первой команде заменён отдельным authorize.py.

# Скилл: Коннектор Google Drive

## Описание
Работа с Google Drive из командной строки: залить файлы (идемпотентно, с конвертацией xlsx → Google Sheets), создать папку, получить список, скачать (Google-форматы экспортируются обратно в xlsx/docx/pptx), открыть доступ по ссылке. Типовой сценарий агентства: залить клиентский отчёт в папку проекта и отправить ссылку — при обновлении файла ссылка остаётся той же и всегда открывает свежую версию.

## Установка
```bash
# скопируй скелет в свой проект (структура из Модуля 1: skills/ + configs/ + data/)
cp -r module-02/14-gdrive-skeleton skills/gdrive/
cd skills/gdrive
pip install -r requirements.txt
```

## Настройка доступа с нуля (Google Cloud)
Если нет ни проекта, ни OAuth-клиента — весь путь по шагам. Если проходил урок 03 (GSC) или 06 (GA4) — проект уже есть, начинай с Шага 2.

**Шаг 1. Проект в Google Cloud.** [console.cloud.google.com](https://console.cloud.google.com) →
селектор проекта → [New Project](https://console.cloud.google.com/projectcreate) → создать и **выбрать**.

**Шаг 2. Включить API** (кнопка Enable):
- **Google Drive API**: <https://console.cloud.google.com/apis/library/drive.googleapis.com>

**Шаг 3. Экран согласия** — [OAuth consent screen](https://console.cloud.google.com/apis/credentials/consent):
User Type **External** → имя приложения и почта. Scope добавлять не обязательно (скилл запросит `drive.file` сам при авторизации). Дальше два пути:
- **Рекомендуется: опубликовать** — кнопка **Publish app** (статус «In production»). Scope `drive.file` — non-sensitive, верификация Google НЕ требуется; refresh_token живёт вечно.
- Оставить **Testing** и добавить свою почту в **Test users** — работает, но токен протухает каждые **7 дней**, авторизацию придётся повторять.

**Шаг 4. OAuth-клиент** — [Credentials](https://console.cloud.google.com/apis/credentials) →
**Create credentials → OAuth client ID** → Application type **Desktop app** → Create →
**Download JSON** → сохранить как `configs/gdrive/credentials.json` (в Git не коммитим!).

**Шаг 5. Авторизоваться** — запусти любую команду, например `python run.py list`.
Откроется браузер: выбрать аккаунт → если появится «Доступ не подтверждён» / «Google hasn't verified this app» → **Дополнительно → Перейти (небезопасно)** (норма для своего приложения) → **Разрешить**.
Итог: `configs/gdrive/token.json` (с refresh_token, обновляется сам — браузер больше не нужен).

**Шаг 6. Проверка** — `python run.py mkdir "Тест"` → в консоли id и ссылка на папку, она видна в твоём Drive.

> **Про scope `drive.file`:** приложение видит **только файлы и папки, созданные им самим**. Это безопасно (даже при утечке токена весь твой диск не виден) и не требует верификации Google. Обратная сторона: `list` не покажет весь диск — только то, что залито этим скиллом.

## Запуск
```bash
# создать (или найти) папку — вернёт id и ссылку
python run.py mkdir "Отчёты SEO"

# залить отчёты с конвертацией в Google Sheets
python run.py upload data/topvisor/*.xlsx --folder-name "Отчёты SEO" --convert

# то же в конкретную папку по ID, без конвертации
python run.py upload отчёт.xlsx --folder 1AbC...

# список видимого приложению (или содержимое папки)
python run.py list
python run.py list --folder 1AbC...

# скачать файл (Google Sheets приедет как .xlsx)
python run.py download 1XyZ... --out data/gdrive

# доступ «всем, у кого есть ссылка» (чтение) + ссылка в консоль
python run.py share 1XyZ...
```

## Поведение заливки (идемпотентность)

Повторная заливка того же файла — «без изменений» (md5 локального файла совпал с `md5Checksum` в Drive, ничего не тратится). Файл изменился — «обновлён»: перезаписывается **та же запись**, id и ссылка сохраняются. Файла нет — «новый».

При `--convert` (xlsx/csv → Google Sheets, docx/md/txt → Google Docs) есть два нюанса:
- Drive хранит сконвертированные файлы **без расширения** («отчёт.xlsx» → «отчёт») — скилл ищет существующий файл и по имени без расширения, дублей не создаёт;
- у Google-форматов нет md5 — они обновляются при каждой заливке.

## Частые ошибки
- **Браузер не открылся / сервер без GUI** — авторизацию нужно один раз пройти на машине с браузером, затем перенести `configs/gdrive/token.json`.
- **`invalid_grant` при refresh** — приложение в статусе Testing (токен живёт 7 дней) или доступ отозван: опубликуй приложение (Шаг 3), удали `token.json`, авторизуйся заново.
- **`list` пустой** — норма для scope drive.file: видны только файлы, созданные этим приложением; залей что-нибудь.
- **404 при download/share** — файл создан не этим приложением (scope не даёт доступ) или неверный ID.

## Структура
- `run.py` — CLI: list / mkdir / upload / download / share
- `gdrive_client.py` — OAuth (credentials.json + token.json, авто-refresh) + Drive API v3: пагинация, find-or-create папки, md5-идемпотентность, конвертация в Google-форматы, экспорт при скачивании, permissions
