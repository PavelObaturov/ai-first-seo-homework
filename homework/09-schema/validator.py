"""
Валидация Schema.org по базе знаний (knowledge_base/).

Два уровня:
  1. Валидность — @type реально существует в словаре schema.org (937 типов),
     свойства известны (наследование учитывается).
  2. SEO-готовность — обязательные и рекомендованные поля по Google/Яндекс
     (schema_kb.json, 39 rich-типов): есть ли обяз. поля, % рекомендованных,
     положен ли rich-сниппет.
"""
import json
from pathlib import Path

_KB = Path(__file__).parent / "knowledge_base"
_TYPES = set(json.loads((_KB / "schema_types.json").read_text(encoding="utf-8")))
_DOMAINS = json.loads((_KB / "schema_properties.json").read_text(encoding="utf-8"))
_PARENTS = json.loads((_KB / "schema_inheritance.json").read_text(encoding="utf-8"))
_RICH = json.loads((_KB / "schema_kb.json").read_text(encoding="utf-8"))
_ALL_PROPS = set(_DOMAINS)          # все известные свойства schema.org


def _type_names(schema):
    t = schema.get("@type", "")
    ts = t if isinstance(t, list) else [t]
    return [str(x).split("/")[-1].split(":")[-1] for x in ts if x]


def _fields(schema):
    return [k for k,v in schema.items() if not k.startswith("@") and v is not None and v != '' and v != [] and v != {}]


def validate_schema(schema: dict) -> dict:
    """Полная проверка одного объекта разметки."""
    names = _type_names(schema)
    primary = names[0] if names else "Unknown"
    unknown_types = [n for n in names if n not in _TYPES]
    fields = _fields(schema)
    unknown_props = [f for f in schema if not f.startswith('@') and f not in _ALL_PROPS]

    # rich-тип: первый из @type, для которого есть запись в справочнике
    kb, kb_type = None, None
    for n in names:
        if n in _RICH and not n.startswith("_"):
            kb, kb_type = _RICH[n], n
            break

    res = {
        "type": primary,
        "all_types": ", ".join(names),
        "valid_type": not unknown_types,
        "unknown_types": ", ".join(unknown_types),
        "unknown_props": ", ".join(unknown_props),
        "in_kb": kb is not None,
        "rich_result": bool(kb and kb.get("rich_result")),
        "required_missing": "",
        "recommended_coverage": "—",
        "recommended_missing": "",
        "note": kb.get("note", "") if kb else "",
    }

    if kb:
        req, rec = kb.get("required", []), kb.get("recommended", [])
        miss_req = [f for f in req if f not in fields]
        miss_rec = [f for f in rec if f not in fields]
        res["required_missing"] = ", ".join(miss_req)
        res["recommended_missing"] = ", ".join(miss_rec)
        res["recommended_coverage"] = f"{len(rec) - len(miss_rec)}/{len(rec)}" if rec else "—"
        res["status"] = "Нет обязательных" if miss_req else \
            ("OK" if not unknown_types else "OK (тип нестандартный)")
    elif not names:
        res["status"] = "Без @type"
    elif unknown_types:
        res["status"] = "Тип не из schema.org"
    else:
        res["status"] = "Валиден (не rich-тип)"

    if unknown_types:
        res['status'] = 'Тип не из schema.org'
    elif unknown_props:
        res['status'] = 'Неизвестные свойства'
    res["valid"] = not unknown_types and not unknown_props and bool(names) and not res['required_missing']
    return res
