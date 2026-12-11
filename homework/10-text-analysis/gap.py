"""
Режим gap — «разрыв спроса и текста»: объединение режимов semantics и phrases.

Полный конвейер одной командой: семантика по URL из вебмастеров (GSC +
Яндекс.Вебмастер) → топ запросов по показам → проверка каждого в тексте
страницы по леммам → отдельно присутствие в сильных зонах (Title/H1/H2).
Итог — список «спрос есть, а фразы в тексте нет».
"""
from fetcher import fetch_html
from semantic import _lemmas
from zones import extract_zones
import semantics_source as src


def _norm(text, strip_stop=True):
    lem = _lemmas(text, strip_stop)
    return " " + " ".join(lem) + " " if lem else ""


def _merge_top(google_rows, yandex_rows, top):
    """Топ-N запросов каждого источника → без дублей, по суммарным показам."""
    merged = {}
    for r in yandex_rows[:top]:
        q = r["query"].strip().lower()
        row = merged.setdefault(q, {"query": q, "imp_y": 0, "imp_g": 0, "pos_g": None})
        row["imp_y"] = r["impressions"]
    for r in google_rows[:top]:
        q = r["query"].strip().lower()
        row = merged.setdefault(q, {"query": q, "imp_y": 0, "imp_g": 0, "pos_g": None})
        row["imp_g"] = r["impressions"]
        row["pos_g"] = r.get("position")
    return sorted(merged.values(), key=lambda x: -(x["imp_y"] + x["imp_g"]))


def collect_semantics(url, site=None, host=None, months=6):
    """Запросы по URL из обоих вебмастеров (любой источник может отсутствовать)."""
    google_rows, yandex_rows = [], []
    if site:
        print(f"-> Google (GSC): запросы для {url}")
        try:
            service = src.gsc_service()
            google_rows = src.gsc_queries(service, site, url, months=months)
            print(f"   Google: {len(google_rows)} запрос(ов)")
        except Exception as e:
            print(f"   [WARN] Google недоступен: {str(e)[:120]}")
    if host:
        print(f"-> Яндекс (Вебмастер): запросы для {url}")
        yandex_rows = src.yandex_queries(host, url)
        print(f"   Яндекс: {len(yandex_rows)} запрос(ов)")
    return google_rows, yandex_rows


def analyze_gap(url, site=None, host=None, months=6, top=30, clean=False,
                strict=False):
    """Полный цикл. Возвращает (строки разрыва, семантика Google, семантика Яндекс).

    strict=False (по умолчанию): запросы сверяются с текстом без стоп-слов —
    «купить утеплитель уфа» == «купить утеплитель в уфе»."""
    google_rows, yandex_rows = collect_semantics(url, site, host, months)
    queries = _merge_top(google_rows, yandex_rows, top)
    if not queries:
        raise SystemExit("Вебмастера не вернули ни одного запроса по этому URL")

    print(f"-> Загрузка страницы: {url}")
    html = fetch_html(url)
    if not html:
        raise SystemExit("Не удалось загрузить страницу")
    zones = extract_zones(html, clean=clean)
    strip = not strict
    body = _norm(zones["body"], strip)
    strong_zones = [_norm(zones[z], strip) for z in ("title", "h1", "h2")]

    print(f"-> Проверяю {len(queries)} запрос(ов) в тексте и сильных зонах")
    rows = []
    for q in queries:
        lem = _lemmas(q["query"], strip)
        if not lem:
            continue
        needle = " " + " ".join(lem) + " "
        in_body = body.count(needle)
        in_strong = sum(z.count(needle) for z in strong_zones)
        if not in_body and not in_strong:
            verdict = "нет в тексте"
        elif not in_strong:
            verdict = "нет в Title/H1/H2"
        else:
            verdict = "ок"
        rows.append({**q, "in_body": in_body, "in_strong": in_strong, "verdict": verdict})
    return rows, google_rows, yandex_rows
