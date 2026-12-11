"""
Проверка вхождения фраз в текст — по ЛЕММАМ и целым словам.
«диван» найдётся как «дивана/диваны», но «картон» НЕ матчится внутри «гипсокартон»
(леммы — отдельные токены, а не подстроки). Многословные фразы ищутся как
непрерывная последовательность лемм.

По умолчанию стоп-слова отбрасываются с обеих сторон — «купить утеплитель уфа»
и «купить утеплитель в уфе» считаются одной фразой. strip_stop=False (--strict)
возвращает точное вхождение со стоп-словами.
"""
import re

import pymorphy3

_MORPH = pymorphy3.MorphAnalyzer()
_WORD = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)
_LEMMA_CACHE = {}

RUS_STOPWORDS = {
    "и", "в", "во", "не", "что", "он", "на", "я", "с", "со", "как", "а", "то", "все", "она",
    "так", "его", "но", "да", "ты", "к", "у", "же", "вы", "за", "бы", "по", "только", "ее",
    "мне", "было", "вот", "от", "меня", "еще", "нет", "о", "из", "ему", "теперь", "когда",
    "даже", "ну", "вдруг", "ли", "если", "уже", "или", "ни", "быть", "был", "него", "до",
    "вас", "нибудь", "опять", "уж", "вам", "ведь", "там", "потом", "себя", "ничего", "ей",
    "может", "они", "тут", "где", "есть", "надо", "ней", "для", "мы", "тебя", "их", "чем",
    "была", "сам", "чтоб", "без", "будто", "раз", "два", "три", "разве",
}


def _lemma(word):
    if word not in _LEMMA_CACHE:
        _LEMMA_CACHE[word] = _MORPH.parse(word)[0].normal_form
    return _LEMMA_CACHE[word]


def _lemmas(text, strip_stop=False):
    lem = [_lemma(w.lower()) for w in _WORD.findall(text or "")]
    if strip_stop:
        lem = [w for w in lem if w not in RUS_STOPWORDS]
    return lem


def _char_lev(a, b):
    """Левенштейн по символам (для опечаток/вариантов написания)."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > 1:
        return 2          # больше порога — точное значение не нужно
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return prev[len(b)]


def _tok_sub_cost(a, b):
    """Цена замены токена: 0 — совпадение, 0.5 — опечатка/вариант написания
    («пеноплекс»/«пеноплэкс»), 2 — разные слова (замена неродственного слова
    частичным вхождением не считается — только перестановка, +-1 слово, опечатка)."""
    if a == b:
        return 0
    if len(a) > 3 and len(b) > 3 and _char_lev(a, b) <= 1:
        return 0.5
    return 2


def _phrase_dist(p, w):
    """Дамерау-Левенштейн по токенам: перестановка соседних слов = 1 операция."""
    lp, lw = len(p), len(w)
    d = [[i + j if i * j == 0 else 0 for j in range(lw + 1)] for i in range(lp + 1)]
    for i in range(1, lp + 1):
        for j in range(1, lw + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1,
                          d[i - 1][j - 1] + _tok_sub_cost(p[i - 1], w[j - 1]))
            if i > 1 and j > 1 and p[i - 1] == w[j - 2] and p[i - 2] == w[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[lp][lw]


def count_partial(text_lemmas, phrase_lemmas, max_dist=1):
    """Частичные вхождения фразы: окна текста с расстоянием 0 < d <= max_dist.

    Частичное = перестановка соседних слов, +-1 слово или опечатка/вариант
    написания. Точные вхождения (d == 0) не считаются и их окрестности
    пропускаются."""
    n = len(phrase_lemmas)
    if not n or not text_lemmas:
        return 0
    # индексы, покрытые точными вхождениями — их окна пропускаем
    covered = set()
    for i in range(len(text_lemmas) - n + 1):
        if text_lemmas[i:i + n] == phrase_lemmas:
            covered.update(range(i, i + n))
    # окно обязано содержать почти все слова фразы (для двухсловных — оба):
    # одиночное «дом» не считается частичным вхождением «каркасный дом»
    required = 1 if n == 1 else max(2, n - 1)
    sizes = [s for s in (n - 1, n, n + 1) if s >= 1]
    partial = 0
    i = 0
    while i < len(text_lemmas):
        best, best_size = None, 0
        for size in sizes:
            if i + size > len(text_lemmas):
                continue
            window = text_lemmas[i:i + size]
            if covered.intersection(range(i, i + size)):
                continue
            matched = sum(1 for pt in phrase_lemmas
                          if any(_tok_sub_cost(pt, wt) <= 0.5 for wt in window))
            if matched < required:
                continue
            dist = _phrase_dist(phrase_lemmas, window)
            if best is None or dist < best:
                best, best_size = dist, size
        if best is not None and 0 < best <= max_dist:
            partial += 1
            i += best_size          # вхождения не пересекаются
        else:
            i += 1
    return partial


def check_keywords_in_text(text, keywords, strip_stop=True):
    """[{keyword, found, count}] — по леммам и границам слова.

    strip_stop=True (по умолчанию): стоп-слова отбрасываются и в тексте,
    и во фразах; strip_stop=False — точное вхождение со стоп-словами."""
    tokens = _lemmas(text, strip_stop)
    results = []
    for kw in keywords:
        kl = _lemmas(kw, strip_stop)
        if not kl:
            continue
        count = count_exact(tokens, kl)
        results.append({"keyword": kw, "found": count > 0, "count": count})
    return results


def count_exact(tokens, phrase):
    """Count token windows, including adjacent/overlapping occurrences."""
    size = len(phrase)
    return sum(tokens[i:i+size] == phrase for i in range(len(tokens)-size+1)) if size else 0
