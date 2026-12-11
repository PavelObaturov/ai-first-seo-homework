# -*- coding: utf-8 -*-
"""Пути и конфиг скилла wordstat (Yandex Search API)."""
from __future__ import annotations

import os
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent          # плоская структура урока
SRC_DIR = SKILL_DIR
PROJECT_ROOT = SKILL_DIR.parents[1]                  # корень проекта

CONFIG_DIR = Path(os.environ.get("WORDSTAT_CONFIG")
                  or PROJECT_ROOT / "configs" / "wordstat")

try:
    from dotenv import load_dotenv
    load_dotenv(CONFIG_DIR / ".env")
    # Ключ мог остаться в конфиге semantics — подхватываем и оттуда,
    # чтобы не заводить один и тот же секрет в двух местах.
    load_dotenv(PROJECT_ROOT / "configs" / "semantics" / ".env")
except ImportError:
    pass

DATA_ROOT = Path(os.environ.get("WORDSTAT_DATA") or PROJECT_ROOT / "data" / "wordstat")


def key_folder() -> tuple[str, str]:
    """(API-ключ, folder_id). Оба обязательны — folderId идёт в теле запроса."""
    key = os.getenv("YANDEX_SEARCHAPI_KEY", "").strip()
    folder = os.getenv("YANDEX_SEARCHAPI_FOLDER", "").strip()
    if not key or not folder:
        raise RuntimeError(
            f"Нет YANDEX_SEARCHAPI_KEY / YANDEX_SEARCHAPI_FOLDER в {CONFIG_DIR / '.env'}. "
            "Где взять — см. SKILL.md, раздел «Получение доступа»."
        )
    return key, folder
