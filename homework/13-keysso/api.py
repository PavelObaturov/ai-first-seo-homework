"""Универсальный доступ к любому эндпоинту Keys.so API.

Работает с любым из 161 эндпоинта по спеке reference/keysso_openapi.json
(человекочитаемая карта — reference/endpoints.md). Берёт на себя авторизацию,
rate-limit, пагинацию и ожидание async-заданий.

Примеры:
    # список эндпоинтов (можно с фильтром по подстроке/тегу)
    python api.py --list
    python api.py --list ссыл

    # описание эндпоинта: параметры и поля ответа из спеки
    python api.py /report/simple/organic/keywords --describe

    # GET одной страницей (query-параметры через --param)
    python api.py /report/simple/organic/keywords --param domain=example.ru --param base=msk

    # GET со всеми страницами → json (+ xlsx)
    python api.py /report/simple/links/backlinks-domains --param domain=example.ru --all --xlsx

    # POST с телом
    python api.py /tools/suggest --method POST --body '{"list":["пластиковые окна"],"region":1}'

    # async: POST-создание → ожидание state → выгрузка результата ({id} = uid/rid из ответа)
    python api.py /tools/extended_keywords --method POST \
        --body '{"base":"msk","list":["окна"],"config":{"similarity":30}}' \
        --await --state-path "/tools/extended_keywords/state/{id}" \
        --result-path "/tools/extended_keywords/{id}" --all --xlsx

Результат по умолчанию: data/keysso/_api/<путь>_<дата>.json (+ .xlsx при --xlsx).
"""

import argparse
import io
import json
import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd

# На Windows консоль по умолчанию cp1252 — ломает кириллицу и «→». Переключаем на UTF-8.
if sys.platform == "win32" and hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from client import KeysoClient

SPEC_PATH = Path(__file__).resolve().parent / "reference" / "keysso_openapi.json"
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "keysso" / "_api"


def load_spec() -> dict:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def _resolve(spec: dict, node):
    if isinstance(node, dict) and "$ref" in node:
        cur = spec
        for part in node["$ref"].split("/")[1:]:
            cur = cur[part]
        return cur
    return node


def _tmpl_to_regex(template: str) -> re.Pattern:
    """Шаблон пути из спеки (/a/<id>/b) → регэксп для сопоставления с конкретным путём."""
    parts = [re.escape(p) if not (p.startswith("<") and p.endswith(">")) else r"[^/]+"
             for p in template.split("/")]
    return re.compile("^" + "/".join(parts) + "$")


def match_endpoint(spec: dict, path: str, method: str) -> tuple[str, dict] | None:
    """Находит операцию в спеке по конкретному пути и методу (учитывает <id>-шаблоны)."""
    method = method.lower()
    path = path.split("?")[0]
    for tmpl, methods in spec["paths"].items():
        if method in methods and _tmpl_to_regex(tmpl).match(path):
            return tmpl, methods[method]
    return None


def cmd_list(spec: dict, needle: str | None) -> None:
    from collections import defaultdict
    groups: dict[str, list[str]] = defaultdict(list)
    for tmpl, methods in spec["paths"].items():
        for method, op in methods.items():
            if method not in ("get", "post", "put", "delete", "patch"):
                continue
            tag = (op.get("tags") or ["—"])[0]
            line = f"{method.upper():6} {tmpl}"
            groups[tag].append(line)
    n = needle.lower() if needle else None
    for tag in sorted(groups):
        lines = [ln for ln in groups[tag] if not n or n in ln.lower() or n in tag.lower()]
        if not lines:
            continue
        print(f"\n## {tag}")
        for ln in sorted(lines):
            print("  " + ln)


def cmd_describe(spec: dict, path: str, method: str) -> None:
    found = match_endpoint(spec, path, method)
    if not found:
        print(f"Эндпоинт не найден в спеке: {method.upper()} {path}")
        print("Проверь путь через: python api.py --list <подстрока>")
        return
    tmpl, op = found
    clean = lambda s: re.sub("<[^>]+>", " ", re.sub("<br>.*", "", s or "")).strip()
    print(f"{method.upper()} {tmpl}")
    if op.get("tags"):
        print("Раздел:", op["tags"][0])
    if op.get("description"):
        print("Описание:", clean(op["description"])[:400])
    params = op.get("parameters", [])
    if params:
        print("\nПараметры (query/path):")
        for p in params:
            p = _resolve(spec, p)
            if "name" not in p:
                continue
            req = "*" if p.get("required") else " "
            print(f"  {req} {p['name']:20} {clean(p.get('description'))[:70]}")
    body = op.get("requestBody")
    if body:
        body = _resolve(spec, body)
        sch = _resolve(spec, body.get("content", {}).get("application/json", {}).get("schema", {}))
        print("\nТело (JSON):")
        print("  " + json.dumps(sch, ensure_ascii=False)[:600])
    resp = _resolve(spec, op.get("responses", {}).get("200", {}))
    sch = _resolve(spec, resp.get("content", {}).get("application/json", {}).get("schema", {}))
    data = sch.get("properties", {}).get("data") if isinstance(sch.get("properties"), dict) else None
    items = _resolve(spec, _resolve(spec, data).get("items", {})) if data else {}
    if items.get("properties"):
        print("\nПоля ответа (data[]):")
        for k, v in items["properties"].items():
            print(f"  {k:16} {clean(_resolve(spec, v).get('description'))[:70]}")


def parse_params(pairs: list[str]) -> dict:
    out = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise SystemExit(f"--param должен быть k=v, получено: {pair}")
        k, v = pair.split("=", 1)
        out[k] = v
    return out


def slugify(path: str) -> str:
    return re.sub(r"[^a-zA-Zа-яА-Я0-9]+", "-", path.strip("/")).strip("-")[:60]


def save(result, path: str, want_xlsx: bool, out: str | None) -> None:
    """Сохраняет json всегда; xlsx — если результат табличный (list или {data:[...]})."""
    out_path = Path(out) if out else DATA_DIR / f"{slugify(path)}_{date.today().isoformat()}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.suffix != ".json":
        out_path = out_path.with_suffix(".json")
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(f"JSON: {out_path}")

    if not want_xlsx:
        return
    rows = result if isinstance(result, list) else (result.get("data") if isinstance(result, dict) else None)
    if not isinstance(rows, list) or not rows:
        print("xlsx пропущен: ответ не табличный (нет списка data).")
        return
    xpath = out_path.with_suffix(".xlsx")
    pd.json_normalize(rows).to_excel(xpath, index=False)
    print(f"XLSX: {xpath} ({len(rows)} строк)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", nargs="?", help="Путь эндпоинта, напр. /report/simple/organic/keywords")
    ap.add_argument("--method", default="GET", help="HTTP-метод (default: GET)")
    ap.add_argument("--param", action="append", help="query-параметр k=v (можно несколько)")
    ap.add_argument("--body", help="Тело запроса JSON-строкой (для POST/PUT/PATCH)")
    ap.add_argument("--all", action="store_true", help="Выкачать все страницы (пагинация)")
    ap.add_argument("--max-rows", type=int)
    ap.add_argument("--per-page", type=int, default=100)
    ap.add_argument("--await", dest="await_", action="store_true",
                    help="async: после POST ждать --state-path, затем забрать --result-path")
    ap.add_argument("--state-path", help="Шаблон пути статуса с {id}, напр. /tools/x/state/{id}")
    ap.add_argument("--result-path", help="Шаблон пути результата с {id}, напр. /tools/x/{id}")
    ap.add_argument("--xlsx", action="store_true", help="Также сохранить xlsx (если ответ табличный)")
    ap.add_argument("--out", help="Файл результата (default: data/keysso/_api/<путь>_<дата>.json)")
    ap.add_argument("--list", nargs="?", const="", metavar="ПОДСТРОКА",
                    help="Показать список эндпоинтов (опц. фильтр по подстроке)")
    ap.add_argument("--describe", action="store_true", help="Показать параметры и поля ответа эндпоинта")
    ap.add_argument("--config", help="Путь к .env с KEYSSO_TOKEN")
    args = ap.parse_args()

    spec = load_spec()

    if args.list is not None:
        cmd_list(spec, args.list or None)
        return

    if not args.path:
        ap.error("нужен путь эндпоинта (или --list / --describe)")

    if args.describe:
        cmd_describe(spec, args.path, args.method)
        return

    api = KeysoClient(config_path=args.config)
    params = parse_params(args.param)
    body = json.loads(args.body) if args.body else None
    method = args.method.upper()

    if args.await_:
        if not (args.state_path and args.result_path):
            ap.error("--await требует --state-path и --result-path (с {id})")
        created = api.post(args.path, json=body, params=params or None)
        job_id = created.get("uid") or created.get("rid")
        if not job_id:
            raise SystemExit(f"В ответе на создание нет uid/rid: {created}")
        print(f"Задание {job_id}")
        api.wait_job(args.state_path.format(id=job_id))
        result_path = args.result_path.format(id=job_id)
        if args.all:
            result = api.fetch_all(result_path, params, per_page=args.per_page, max_rows=args.max_rows)
        else:
            result = api.get(result_path, params)
        save(result, result_path, args.xlsx, args.out)
        return

    if method == "GET":
        if args.all:
            result = api.fetch_all(args.path, params, per_page=args.per_page, max_rows=args.max_rows)
        else:
            result = api.get(args.path, params)
    else:
        result = api.post(args.path, json=body, params=params or None)

    save(result, args.path, args.xlsx, args.out)


if __name__ == "__main__":
    main()
