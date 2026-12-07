# SERP + text analysis

Объединяет сохранённый результат `pos_extended` с JSON режима `ngrams` из `text-analysis`.
Выход содержит подсветки TOP, частотные словари Title и сниппетов, исходные сниппеты и
сопоставление терминов TOP с анализируемой страницей. Сетевых запросов инструмент не делает.

```powershell
python run.py --serp-json SERP.json --page-json NGRAMS.json --output NEW.json
```

`test_fixture` всегда остаётся явно помеченным: такой отчёт проверяет программу, но не доказывает
фактические позиции сайта.
