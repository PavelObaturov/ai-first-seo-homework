# 11 — SERP research: живой TOP и текстовый анализ

Навык объединяет сбор точного ядра страницы, сохранённые ответы поисковой выдачи и текстовый аудит страницы. В исправленном прогоне для `https://vorota-vam.ru/otkat/` использованы реальные ответы XMLRiver, а не `test_fixture`.

## Что выполнено

- 50 запросов выбраны по показам Яндекс.Вебмастера для точного URL;
- последняя точная GSC-выгрузка сохранена как отдельный источник;
- снят TOP‑10 в Google и Яндексе: 100 успешных ответов, 0 ошибок;
- сырые XML-ответы сохраняются отдельно с SHA‑256;
- свой домен исключается из конкурентных агрегатов;
- сформированы подсветки, Title, n‑граммы, Google features, URL-чемпионы и полные сниппеты;
- страница проверяется по 15 пунктам, оценки A/B/C не подменяют неизвестные данные нулём;
- создаются Excel, Markdown, HTML, JSON и история запусков.

## Основные команды

Полный workflow запускается одной явной командой. Платный сбор не скрыт: он включается только флагом `--collect-live-serp` и ограничен `--max-cost`:

```powershell
python run.py `
  --url "https://vorota-vam.ru/otkat/" `
  --prepared-input prepared_core.json `
  --html-file page.html `
  --page-manifest manifest.json `
  --collect-live-serp `
  --live-output-dir live_serp `
  --vault-app "ПУТЬ_К_ПРИЛОЖЕНИЮ_SEO/app" `
  --top 50 --workers 4 --max-cost 3 `
  --engine both `
  --report-dir report `
  --no-previous
```

Ключи читаются из зашифрованного локального хранилища приложения SEO. В bundle, консоль и Git они не записываются. До запроса проверяются тариф, доступность движков, баланс и `--max-cost`.

После первого запуска отчёт можно повторно построить только по сохранённым входам, без расхода API:

```powershell
python run.py `
  --url "https://vorota-vam.ru/otkat/" `
  --prepared-input live_serp/prepared_input.json `
  --serp-bundle live_serp/serp_bundle.json `
  --engine both `
  --report-dir report `
  --no-previous
```

## Проверка

```powershell
python -m unittest discover -s . -p "test_*.py" -v
```

В итоговом прогоне проходят 58 тестов. Excel дополнительно проверен на ошибки формул, структуру XML, оформление и визуальную читаемость всех 13 листов.

## Ограничения фактического прогона

- GSC использован из последней сохранённой точной выгрузки: текущий OAuth refresh token требует повторной авторизации (`invalid_grant`).
- Яндекс.Вебмастер получен заново 11 декабря 2026 года.
- HTML страницы — последний проверенный снимок от 23 ноября 2026 года; он не назван свежей загрузкой.
- Это baseline до изменений сайта. Второй прогон с улучшением возможен только после согласованных правок страницы и повторного наблюдения.

Результаты: `reports/serp_research_live_top50.xlsx`, `reports/serp_research_recommendations.md`, `reports/serp_research_verification.json`.
