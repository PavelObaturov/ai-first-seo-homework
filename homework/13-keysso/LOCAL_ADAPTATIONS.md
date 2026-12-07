# Локальная адаптация Keys.so

- Рабочая копия подготовлена из `13-keysso-skeleton` курса.
- Токен читается из `KEYSSO_TOKEN`, стандартного `.env` или явно указанного `--config`.
- Секрет не записывается в код, отчёты или журнал. В Git хранится только `.env.example`.
- Добавлены явные ошибки для 401/402/403, поддержка `Retry-After` при 429 и потолок `per_page=500`.
- Пагинация удаляет дубли по `(word, url, pos)`, `max_rows` ограничивает итог.
- Восемь автономных тестов проходят без сети и не расходуют квоту.
- Живой `limits` и выгрузки отложены: локального `KEYSSO_TOKEN` не найдено. Это не считается
  выполненным API-прогоном, но коннектор и команды готовы к нему.

Проверка после добавления токена:

```powershell
python report.py limits --config D:\path\to\keysso.env
python report.py organic-keywords --domain example.ru --base msk --max-rows 200 --config D:\path\to\keysso.env
python report.py organic-competitors --domain example.ru --base msk --max-rows 200 --config D:\path\to\keysso.env
python semantics.py similar --keyword "пример" --base msk --max-rows 200 --config D:\path\to\keysso.env
```
