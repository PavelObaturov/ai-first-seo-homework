"""
Извлечение зон документа из HTML: Title, Description, H1, H2, H3,
анкоры ссылок, основной текст. Адаптировано из боевого text_service.
"""
from collections import Counter

from bs4 import BeautifulSoup

# Код вырезается всегда; сквозные блоки (меню/шапка/футер) — только при clean=True.
_CODE = ["script", "style", "noscript", "svg", "iframe"]
_THROUGH = ["nav", "header", "footer", "aside", "form", "input", "select",
            "textarea", "button"]

ZONE_ORDER = ["title", "description", "h1", "h2", "h3", "links", "body"]
ZONE_LABELS = {"title": "Title", "description": "Description", "h1": "H1",
               "h2": "H2", "h3": "H3", "links": "Анкоры ссылок", "body": "Текст"}


def _dedup(texts, max_repeats=2):
    """Повторяющиеся анкоры (меню и т.п.) оставляем не более max_repeats раз."""
    counts = Counter(texts)
    seen = Counter()
    out = []
    for t in texts:
        seen[t] += 1
        if counts[t] <= max_repeats or seen[t] <= max_repeats:
            out.append(t)
    return out


def extract_zones(html, clean=False):
    """HTML → {зона: текст}. Зоны: title/description/h1/h2/h3/links/body.

    clean=False — body по всей видимой странице (меню/футер включены);
    clean=True — сквозные блоки вырезаются, остаётся основной контент."""
    soup = BeautifulSoup(html or "", "html.parser")

    for tag in soup(_CODE + (_THROUGH if clean else [])):
        tag.decompose()

    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    desc_tag = soup.find("meta", attrs={"name": "description"})
    description = desc_tag.get("content", "") if desc_tag else ""
    h1 = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
    h2 = [h.get_text(" ", strip=True) for h in soup.find_all("h2")]
    h3 = [h.get_text(" ", strip=True) for h in soup.find_all("h3")]
    links = _dedup([a.get_text(" ", strip=True) for a in soup.find_all("a")
                    if 1 < len(a.get_text(strip=True)) < 200])

    body = (soup.find('body') or soup).get_text(" ", strip=True)

    return {
        "title": title,
        "description": description,
        "h1": " | ".join(h1),
        "h2": " | ".join(h2),
        "h3": " | ".join(h3),
        "links": " | ".join(links),
        "body": body,
    }
