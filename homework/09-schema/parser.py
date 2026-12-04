"""
Извлечение микроразметки Schema.org из HTML — универсально.

JSON-LD: разворачивает @graph (Yoast/WordPress), проходит вложенные объекты
(Offer внутри Product, Question внутри FAQPage), собирает КАЖДЫЙ объект с @type.
Microdata: без «слипания» — берём только прямые itemprop, не чужих вложенных.
"""
import json

from bs4 import BeautifulSoup


def _walk(node, out):
    """Собирает все словари с @type (в т.ч. вложенные и внутри @graph)."""
    if isinstance(node, list):
        for x in node:
            _walk(x, out)
    elif isinstance(node, dict):
        if "@graph" in node:                 # Yoast/WordPress: вся разметка в @graph
            _walk(node["@graph"], out)
        if "@type" in node:
            out.append(node)
        for key, val in node.items():         # вложенные типизированные объекты
            if key not in ("@type", "@context", "@graph"):
                _walk(val, out)


def extract_jsonld(html: str, errors=None) -> list:
    """Все объекты JSON-LD с @type (плоско, включая вложенные)."""
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for script in soup.find_all("script", {"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            _walk(json.loads(raw), out)
        except (json.JSONDecodeError, TypeError) as error:
            if errors is not None:
                errors.append(type(error).__name__)
            continue
    return out


def _direct_itemprops(item):
    """itemprop, принадлежащие ИМЕННО этому itemscope (без чужих вложенных)."""
    props = {}
    for prop in item.find_all(attrs={"itemprop": True}):
        owner = prop.find_parent(attrs={"itemscope": True})
        if owner is not item:                 # свойство другого (вложенного) объекта
            continue
        key = prop["itemprop"]
        val = prop.get("content") or prop.get('src') or prop.get('datetime') or (prop.get("href") if prop.name == "a" else None) \
            or prop.get_text(strip=True)
        props.setdefault(key, val)
    return props


def extract_microdata(html: str) -> list:
    """Microdata (itemscope/itemprop) без слипания вложенных элементов."""
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for item in soup.find_all(attrs={"itemscope": True}):
        itype = item.get("itemtype", "")
        schema = {"@type": itype.rstrip("/").split("/")[-1] if itype else "Unknown"}
        schema.update(_direct_itemprops(item))
        out.append(schema)
    return out


def extract_all_schemas(html: str, errors=None) -> list:
    """Вся разметка страницы: JSON-LD + Microdata."""
    return extract_jsonld(html, errors=errors) + extract_microdata(html)
