"""Классификация на инфо / коммерцию / SERM.

- URL — по сегментам пути: основной способ для профиля конкурентов (scout).
- Запрос — по словам-интентам: для классификации гэп-запросов (фаза 2,
  будет донастраиваться под ниши).

Токены дополняй под нишу. Приоритет классов: serm -> commercial -> info.
"""

import re
from urllib.parse import urlparse

# Токены сегментов пути URL (сегмент равен токену или начинается с него)
URL_SEGMENTS = {
    "commercial": ["catalog", "katalog", "cat", "product", "prod", "goods", "tovar", "tovary",
                   "shop", "store", "buy", "order", "zakaz", "price", "uslugi", "service", "services"],
    "info": ["blog", "article", "articles", "stat", "stati", "news", "novost", "novosti",
             "topic", "faq", "help", "guide", "info", "wiki"],
    "serm": ["otzyv", "otzyvy", "otziv", "review", "reviews"],
}

# Слова-интенты в тексте запроса (подстрочный матч; стеммы для словоформ)
QUERY_INTENTS = {
    "commercial": ["куп", "цена", "цены", "цену", "стоимость", "достав", "заказ",
                   "недорого", "под ключ", "прайс", "магазин", "заказать"],
    "info": ["как ", "где ", "почему", "зачем", "можно", "инструкц", "выбрать", "выбор",
             "что такое", "какой", "сколько", "своими руками", "нужно ли"],
    "serm": ["отзыв"],
}

PRIORITY = ("serm", "commercial", "info")


def classify_url(url: str) -> str:
    """info | commercial | serm | other — по сегментам пути URL."""
    path = urlparse(url if "//" in url else "//" + url).path.lower()
    segments = [s for s in re.split(r"[/_\-.]", path) if s]
    for cls in PRIORITY:
        for token in URL_SEGMENTS[cls]:
            if any(seg == token or seg.startswith(token) for seg in segments):
                return cls
    return "other"


def classify_query(word: str) -> str:
    """info | commercial | serm | other — по словам-интентам запроса."""
    w = word.lower()
    for cls in PRIORITY:
        for token in QUERY_INTENTS[cls]:
            if token in w:
                return cls
    return "other"
