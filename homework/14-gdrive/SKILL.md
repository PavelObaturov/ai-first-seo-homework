> Рабочая копия 24.11.2026: локальная подготовка, 12 тестов без сети. Drive пока не подключён.
> Изменяющие команды без --apply показывают только план. Текущие ограничения: [LOCAL_ADAPTATIONS.md](LOCAL_ADAPTATIONS.md).
> Авторский текст ниже сохранён; автоматический вход при первой команде заменён отдельным authorize.py.

# Скилл: Коннектор Google Drive

## Назначение
Простая работа с Google Drive из командной строки: список файлов, создание папок, идемпотентная заливка (с конвертацией xlsx → Google Sheets), скачивание (Google-форматы экспортируются в xlsx/docx/pptx) и расшаривание по ссылке. Типовой сценарий: залить клиентский отчёт в папку проекта и получить ссылку.

## Архитектура
- `run.py` — CLI с подкомандами: `list` / `mkdir` / `upload` / `download` / `share`.
- `gdrive_client.py` — OAuth-авторизация (credentials.json + token.json, авто-refresh), Drive API v3: список с пагинацией, find-or-create папки, идемпотентная заливка по md5, download с экспортом Google-форматов, permissions «anyone → reader».

## Конфигурация
`configs/gdrive/` (не в Git):
- `credentials.json` — OAuth-клиент типа **Desktop application** из Google Cloud Console (APIs & Services → Credentials), с включённым Google Drive API;
- `token.json` — создаётся сам при первом запуске (откроется браузер), дальше живёт на refresh_token.

Scope — `drive.file`: приложение видит **только файлы и папки, созданные им самим**. Это non-sensitive scope: не требует верификации приложения Google, но `list` не покажет чужие файлы диска — только свои. Чтобы refresh_token не протухал за 7 дней, приложение в OAuth consent screen должно быть в статусе «In production».

## Запуск
```bash
python run.py list                                   # всё, что видит приложение
python run.py mkdir "Отчёты SEO" [--parent <ID>]     # найти или создать папку
python run.py upload отчёт.xlsx --folder <ID>        # идемпотентная заливка
python run.py upload *.xlsx --folder-name "Отчёты" --convert   # xlsx → Google Sheets
python run.py download <FILE_ID> [--out data/gdrive]
python run.py share <FILE_ID>                        # доступ по ссылке (чтение)
```

## Ключевые решения
- **Идемпотентность:** md5 локального файла сравнивается с `md5Checksum` в Drive — совпало: «без изменений» (квота и история версий не тратятся), отличается: обновление **той же записи** (id и ссылка сохраняются), нет: создание.
- **Конвертация** (`--convert`): xlsx/csv → Google Sheets, docx/md/txt → Google Docs. Drive хранит сконвертированные файлы **без расширения** («отчёт.xlsx» → «отчёт») — заливка ищет существующий файл и по имени без расширения, чтобы не плодить дубли. У Google-форматов нет md5 — они всегда обновляются.
- **Download** Google-форматов — через export: Sheets → .xlsx, Docs → .docx, Slides → .pptx; обычные файлы качаются как есть.
- **share** — permission `anyone/reader`: ссылку можно отправлять клиенту без доступа к диску.

## Ошибки
- «Нет credentials.json» — создай OAuth-клиент (Desktop app) в Google Cloud Console и положи JSON в `configs/gdrive/`.
- `invalid_grant` при refresh — токен отозван или приложение в статусе Testing (токен живёт 7 дней): переведи в «In production» и удали token.json — пройдёшь авторизацию заново.
- `list` пустой — это норма для scope drive.file: видны только файлы, созданные этим приложением; залей что-нибудь.
- 404 на download/share — файл создан не этим приложением (scope не даёт доступ) или неверный ID.
