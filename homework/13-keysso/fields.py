"""Русские названия колонок для xlsx-выгрузок — как в интерфейсе Keys.so.

JSON-выгрузки сохраняют исходные имена полей API; переименование
применяется только к xlsx (человекочитаемый артефакт).
"""

# Общие поля (одинаковый смысл во всех отчётах)
COMMON_RU = {
    "word": "Запрос",
    "ws": "Wordstat",
    "wsk": '"!Wordstat"',
    "superwsk": '"[!Wordstat]"',
    "kei": "KEI",
    "numwords": "Слов",
    "adscnt": "Объяв",
    "docs": "Документов",
    "wizardscount": "Колдунщики",
    "wizards": "Колдунщики (какие)",
    "avbid": "Ср. цена клика",
    "pos": "Позиция",
    "url": "URL",
    "isgeo": "Топоним",
    "isquest": "Вопрос",
    "nw": "Новый запрос",
    "delta": "Изменение позиции",
    "serpf": "Дата изменения позиции",
    "vis": "Видимость",
    "dr": "DR",
}

# Переопределения по типам отчётов (report.py / semantics.py)
REPORT_RU = {
    "organic-keywords": {},
    "organic-lost": {},
    "organic-pages": {
        "it1": "Топ 1", "it3": "Топ 3", "it5": "Топ 5",
        "it10": "Топ 10", "it50": "Топ 50",
        "new_url": "Новый URL", "found_date": "Дата обнаружения",
    },
    "organic-pages-with-keys": {
        "it1": "Топ 1", "it3": "Топ 3", "it5": "Топ 5",
        "it10": "Топ 10", "it50": "Топ 50",
    },
    "organic-competitors": {
        "name": "Домен",
        "perc": "Похожесть %",
        "theme": "Тематичность %",
        "cnt": "Общих ключей в топ-50",
        "it1": "Топ 1", "it3": "Топ 3", "it5": "Топ 5",
        "it10": "Топ 10", "it50": "Топ 50",
        "pagesinindex": "Страниц в выдаче",
        "vis": "Трафик из поиска",
        "adkeyscnt": "Запросов в контексте",
        "adtraf": "Трафик из контекста",
        "adcost": "Бюджет контекста",
    },
    "links-backlinks": {
        "anchor": "Анкор",
        "source_name": "Домен-источник",
        "source_url": "URL-источник",
        "url": "Целевой URL",
        "source_dr": "DR источника",
        "source_ip": "IP источника",
        "source_title": "Title источника",
        "link_type": "Тип ссылки",
        "rel_type": "Атрибут (follow/nofollow)",
        "status": "Статус",
        "created_at": "Дата обнаружения",
        "updated_at": "Дата проверки",
        "domain_exist": "Домен в базе",
    },
    "links-domains": {
        "name": "Домен",
        "outlinks_count": "Исходящих ссылок",
        "outlinks_active_count": "Исходящих активных",
        "outlinks_archive_count": "Исходящих архивных",
        "ips": "Ссылающихся IP",
        "total_backdomains_count": "Входящих ссылок всего",
        "total_outdomains_count": "Исходящих ссылок всего",
        "rel_type": "Атрибут (follow/nofollow)",
        "vis": "Трафик/сутки",
    },
    "links-anchors": {
        "anchor": "Анкор",
        "backlinks_count": "Кол-во ссылок",
        "words_count": "Слов в анкоре",
        "link_type": "Тип ссылки",
        "rel_type": "Атрибут (follow/nofollow)",
        "statuses": "Статусы",
    },
    "links-outlinks-domains": {
        "name": "Домен",
        "backlinks_count": "Входящих ссылок",
        "backlinks_active_count": "Входящих активных",
        "backlinks_archive_count": "Входящих архивных",
        "ips": "Ссылающихся IP",
        "total_backdomains_count": "Входящих ссылок всего",
        "total_outdomains_count": "Исходящих ссылок всего",
        "rel_type": "Атрибут (follow/nofollow)",
        "vis": "Трафик/сутки",
        "statuses": "Статусы",
    },
    # групповой отчёт по доменам
    "group-domains": {
        "name": "Домен", "path": "Раздел",
        "it1": "Топ 1", "it3": "Топ 3", "it5": "Топ 5", "it10": "Топ 10", "it50": "Топ 50",
        "pagesinindex": "Страниц в выдаче", "vis": "Трафик из поиска",
        "adscnt": "Объяв", "adkeyscnt": "Запросов в контексте",
        "adtraf": "Трафик из контекста", "adcost": "Бюджет контекста",
    },
    "group-concurents": {
        "name": "Домен", "perc": "Похожесть %", "cnt": "Общих ключей в топ-50",
        "it1": "Топ 1", "it3": "Топ 3", "it5": "Топ 5", "it10": "Топ 10", "it50": "Топ 50",
        "pagesinindex": "Страниц в выдаче", "vis": "Трафик из поиска",
        "adscnt": "Объяв", "adkeyscnt": "Запросов в контексте",
        "adtraf": "Трафик из контекста", "adcost": "Бюджет контекста",
    },
    "group-keywords": {
        "word": "Запрос", "weight": "Конкурентов в топ-50",
    },
    "group-sitepages": {
        "domain": "Домен", "url": "URL",
        "it1": "Топ 1", "it3": "Топ 3", "it5": "Топ 5", "it10": "Топ 10", "it50": "Топ 50",
        "vis": "Видимость",
    },
    # семантика
    "similar": {"cnt": "Похожесть %"},
    "extend": {
        "cnt": "Похожесть %",
        "source_key": "Исходная фраза",
        "destination_key": "Запрос",
        "addition": "Хвост",
    },
    "frequency": {},
    "suggest": {},
}


def ru_columns(report: str, columns) -> dict:
    """Словарь переименования колонок df под интерфейс Keys.so.

    Колонки вида wizards.<id> получают префикс «Колдунщик».
    """
    mapping = {**COMMON_RU, **REPORT_RU.get(report, {})}
    out = {}
    for col in columns:
        if col in mapping:
            out[col] = mapping[col]
        elif col.startswith("wizards."):
            out[col] = f"Колдунщик {col.split('.', 1)[1]}"
    return out
