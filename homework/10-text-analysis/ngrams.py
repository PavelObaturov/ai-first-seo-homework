"""
N-граммный анализ по зонам документа + подсчёт вхождений фраз.

Из ключевых фраз строятся уни-/би-/триграммы лемм (стоп-слова отбрасываются),
затем считается число вхождений — в основном тексте («Кол-во») и отдельно
в каждой зоне документа: Title, Description, h1, h2, h3, <a> (анкоры ссылок).
Подсчёт по границам слов («мать» не матчится внутри «материнство»).
Фразы целиком считаются по полной цепочке лемм (со стоп-словами).
Дополнительно строятся частотные словари n-грамм самой страницы.
Адаптировано из боевого ngram_service (web/services).
"""
from collections import Counter

from semantic import _lemmas, RUS_STOPWORDS, count_partial, count_exact

# (ключ зоны в zones.py, заголовок колонки в отчёте)
REPORT_ZONES = [("title", "Title"), ("description", "Description"),
                ("h1", "h1"), ("h2", "h2"), ("h3", "h3"), ("links", "<a>")]


def _norm(text, strip_stop):
    """Текст → ' лемма лемма ... ' (с пробелами по краям для поиска по границам)."""
    lem = _lemmas(text)
    if strip_stop:
        lem = [w for w in lem if w not in RUS_STOPWORDS]
    return " " + " ".join(lem) + " " if lem else ""


def build_ngrams(keywords):
    """Фразы → (униграммы, биграммы, триграммы) лемм без стоп-слов."""
    uni, bi, tri = set(), set(), set()
    for kw in keywords:
        lem = [w for w in _lemmas(kw) if w not in RUS_STOPWORDS]
        uni.update(lem)
        bi.update(" ".join(lem[i:i + 2]) for i in range(len(lem) - 1))
        tri.update(" ".join(lem[i:i + 3]) for i in range(len(lem) - 2))
    return sorted(uni), sorted(bi), sorted(tri)


def _count_one(item, norm_body, norm_zones):
    """(кол-во в тексте, {зона: кол-во}) для одной леммы/n-граммы."""
    phrase = item.split()
    count = count_exact(norm_body.split(), phrase)
    by_zone = {z: count_exact(norm_zones[z].split(), phrase)
               for z, _ in REPORT_ZONES}
    return count, by_zone


def text_ngram_freq(norm_text, n, min_freq=2):
    """Частотный словарь n-грамм текста: [(n-грамма, частота)], частота >= min_freq.
    Чисто числовые токены (цены, даты) отбрасываются, как в боевом сервисе."""
    tokens = [t for t in norm_text.split() if not t.isdigit()]
    cnt = Counter(" ".join(tokens[i:i + n]) for i in range(len(tokens) - n + 1))
    return [(g, c) for g, c in cnt.most_common() if c >= min_freq]


def analyze_zones(zones, keywords, min_freq=2, strict=False):
    """Полный анализ: фразы и n-граммы ключей + частотные словари страницы.

    strict=False (по умолчанию): фразы считаются без стоп-слов —
    «купить утеплитель уфа» == «купить утеплитель в уфе»;
    strict=True — точное вхождение со стоп-словами."""
    body_kw = _norm(zones["body"], strip_stop=not strict)
    body_ng = _norm(zones["body"], strip_stop=True)
    zones_kw = {z: _norm(zones[z], strip_stop=not strict) for z, _ in REPORT_ZONES}
    zones_ng = {z: _norm(zones[z], strip_stop=True) for z, _ in REPORT_ZONES}

    key_rows = []
    body_tokens = body_kw.split()
    for kw in keywords:
        kw_lemmas = _lemmas(kw, strip_stop=not strict)
        lemma = " ".join(kw_lemmas)
        count, by_zone = _count_one(lemma, body_kw, zones_kw)
        partial = count_partial(body_tokens, kw_lemmas)
        key_rows.append({"phrase": kw, "lemma": lemma, "count": count,
                         "partial": partial, "zones": by_zone})

    body_ng_tokens = body_ng.split()

    def ngram_rows(items, with_partial=False):
        rows = []
        for item in items:
            count, by_zone = _count_one(item, body_ng, zones_ng)
            row = {"ngram": item, "count": count, "zones": by_zone}
            if with_partial:
                row["partial"] = count_partial(body_ng_tokens, item.split())
            rows.append(row)
        rows.sort(key=lambda r: -r["count"])
        return rows

    def dict_rows(n):
        rows = []
        for gram, count in text_ngram_freq(body_ng, n, min_freq):
            _, by_zone = _count_one(gram, body_ng, zones_ng)
            rows.append({"ngram": gram, "count": count, "zones": by_zone})
        return rows

    uni, bi, tri = build_ngrams(keywords)
    return {
        "keywords": key_rows,
        "unigrams": ngram_rows(uni, with_partial=True),
        "bigrams": ngram_rows(bi, with_partial=True),
        "trigrams": ngram_rows(tri, with_partial=True),
        "dict_unigrams": dict_rows(1),
        "dict_bigrams": dict_rows(2),
        "dict_trigrams": dict_rows(3),
        "raw": dict(zones),
        "text_words": len(_lemmas(zones["body"])),
    }
