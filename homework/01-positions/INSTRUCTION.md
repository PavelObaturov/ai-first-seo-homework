# Инструкция: Съём позиций

Скилл уже настроен для работы с реальным XMLRiver API. Нужно только добавить ключи и запустить.

## Шаг 0. Подготовка

1. Зарегистрируйся на https://xmlriver.com/ и получи `user_id` + `api_key`
2. Скопируй `config.env.example` в `config.env`:
   ```bash
   cp config.env.example config.env
   ```
3. Запиши реальные ключи в `config.env`:
   ```env
   XMLRIVER_USER_ID=your_user_id
   XMLRIVER_API_KEY=your_api_key
   ```

## Шаг 1. Первый прогон — Яндекс

Мок-режима нет: скилл всегда ходит в реальный XMLRiver. В примере 6 ключей — это копейки.
Без ключей в `config.env` скилл сразу остановится с `[ERROR]` и путём к файлу.

```bash
python run.py --input data/keywords_example.xlsx --domain твой-домен.com --engine yandex
```

Ты должен увидеть:
- ✅ Входные данные корректны
- → Ключей для проверки: N
- Прогресс-бар
- ✅ Результат сохранён
- Статистику

## Шаг 2. Google

Google отдаёт ~10 URL за запрос, поэтому скилл ходит постранично до ТОП-30:

```bash
python run.py --input data/keywords_example.xlsx --domain твой-домен.com --engine google
```

## Шаг 3. Многопоточность

По умолчанию используется 8 потоков. Можно изменить:

```bash
python run.py --input data/keywords_example.xlsx --domain твой-домен.com --engine yandex --threads 4
```

## Шаг 4. Проверка

- [ ] Результат сохранился в `data/<домен>_<ДД.ММ.ГГГГ>.xlsx` (по умолчанию — листы позиций и конкурентов)
- [ ] Кэш SERP создался в `data/cache.json`
- [ ] Повторный запуск (в т.ч. другой домен по тем же запросам) быстрее — берёт из кэша
- [ ] `--engine both` снимает обе ПС; `--city Минск` для Google даёт белорусскую выдачу
- [ ] Нет критических ошибок в консоли

## Шаг 5. Сохранение

```bash
git add .
git commit -m "feat: скилл съёма позиций через XMLRiver"
git push
```

Проверь, что `config.env` не попал в репозиторий (должен быть в `.gitignore`).

## Если что-то пошло не так

1. **API не отвечает** — проверь ключи в `config.env` и баланс XMLRiver; запусти на 1–2 ключах
2. **Excel не читается** — проверь `validate_input.py`, убедись, что есть колонка `keyword`
3. **Ошибка 111 / 101** — XMLRiver перегружен, попробуй позже или уменьши `--threads`
4. **Хочешь доработать скилл** — открой `SKILL.md` и попроси AI помочь
