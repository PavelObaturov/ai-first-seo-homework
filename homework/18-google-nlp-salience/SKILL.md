---
name: google-nlp-v1-salience
description: Извлекает сущности и их значимость (salience) через Google Cloud Natural Language API v1 — из переданного текста или из топа выдачи по запросу. Второй режим снимает топ-10, склеивает страницы в один документ и отдаёт таблицу «сущность, тип, salience, упоминания» в Excel: это тема глазами Google, включая термины, которых нет в запросе. Использовать v1, а не v2: во второй версии вместо salience отдаётся вероятность упоминания.
---

> Рабочая копия24.11.2026: 12 offline-тестов и отчёт по готовому примеру автора; новых Cloud/SERP-запросов0.
> Текстовый анализ по умолчанию только план, таблица — --entities-json. Live topic-ветка отложена.
> Текущий порядок и ограничения: [LOCAL_ADAPTATIONS.md](LOCAL_ADAPTATIONS.md). Авторский текст ниже сохранён.



# Google NLP v1 Salience

Два режима. `scripts/analyze_entities_v1.py` — разбор переданного текста.
`scripts/topic_entities.py` — сущности темы: снимает топ выдачи по запросу,
склеивает страницы в один документ и отдаёт таблицу в Excel.

## Сущности темы

```bash
python scripts/topic_entities.py "имплантация зубов"
python scripts/topic_entities.py "купить теплицу" --engine yandex --region 2
```

Зачем это нужно. Частотный анализ считает слова, которые мы уже знаем, —
круг замкнут. Сущности размыкают его: Google показывает, о чём тексты в
топе **по его мнению**, включая понятия, которых нет в запросе. На теме
имплантации так всплыли «синус-лифтинг», «экспресс-имплантация» и
«хирург-имплантолог».

Три решения, которые нельзя менять не подумав:

**Один документ, а не десять.** Salience нормализуется по отправленному
документу, оценки из разных документов несравнимы. Топ склеивается в один
текст — получается единая шкала для темы.

**В документ идут Title, H1, H2 и первые 60 слов**, а не полные тексты.
Иначе один многословный сайт перевесит остальных: на боевой выборке один
документ имел 26 тысяч слов против двух-трёх тысяч у соседей.

**Сущности схлопываются по начальной форме.** Google дробит их по типу
(одно слово приходит как OTHER, CONSUMER_GOOD и WORK_OF_ART) и по падежу
(«имплант», «импланта», «имплантов»). Salience при этом делится между
строками, и без схлопывания картина ломается. Дефис сохраняется:
«синус-лифтинг» — цельный термин.

Стоп-лист источников: маркетплейсы, соцсети, отзовики, справочники и сами
поисковики. В топ они попадают весом домена, а не ответом на запрос, и
почти все отдают пустую страницу без JavaScript.

Результат — книга на три листа: сущности, источники, методика.
Ключи XMLStock или XMLRiver берутся из `.env` скилла или конфигов соседей.

## Разбор своего текста

Use `scripts/analyze_entities_v1.py` for deterministic extraction. It accepts
text via `--text`, a UTF-8 file via `--file`, or stdin. Use `--output` when the
result should be saved instead of printed.

The script loads credentials from this skill's `.env`. Keep `.env` and
`credentials.json` private; never print their contents or include them in Git.

Important behavior:

- Send text only when the user has asked for Google Cloud analysis.
- Keep API v1. The required document-level `salience` field is not available
  from v2.
- Return every entity type. Do not apply the filtering used by the content
  outline pipeline.
- Keep one API request per document. Do not chunk silently because salience is
  normalized for the submitted document and scores from separate chunks are
  not directly comparable.
- Results are sorted by descending salience and include metadata, all mentions,
  mention offsets, mention types, and any sentiment fields populated by Google.

Examples:

```powershell
python scripts/analyze_entities_v1.py --text "Яндекс открыл офис в Москве"
python scripts/analyze_entities_v1.py --file article.txt --output entities.json
Get-Content article.txt -Raw | python scripts/analyze_entities_v1.py
```
