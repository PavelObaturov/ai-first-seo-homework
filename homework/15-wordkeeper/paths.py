# -*- coding: utf-8 -*-
"""Пути и конфиг коннектора Word-Keeper.

Раскладка — конвенция Модуля 1: skills/ + configs/ + data/ в корне проекта.
Скилл лежит в skills/wordkeeper/, конфиг — в configs/wordkeeper/.env,
результаты — в data/wordkeeper/.
"""
from __future__ import annotations

import os
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent          # skills/wordkeeper
PROJECT_ROOT = SKILL_DIR.parents[1]                   # корень проекта

CONFIG_DIR = Path(os.environ.get("WORDKEEPER_CONFIG")
                  or PROJECT_ROOT / "configs" / "wordkeeper")

try:
    from dotenv import load_dotenv
    load_dotenv(CONFIG_DIR / ".env")
except ImportError:
    pass

DATA_ROOT = Path(os.environ.get("WORDKEEPER_DATA") or PROJECT_ROOT / "data" / "wordkeeper")
STATE_DIR = SKILL_DIR / "state"                       # браузерный профиль (сессия кабинета)
BROWSER_PROFILE = STATE_DIR / "profile"


def token() -> str:
    t = os.getenv("WORDKEEPER_TOKEN", "").strip()
    if not t:
        raise RuntimeError(
            f"Нет WORDKEEPER_TOKEN в {CONFIG_DIR / '.env'} — возьми токен в личном "
            "кабинете word-keeper.ru (нужен действующий платный тариф)")
    return t


def credentials() -> tuple[str, str]:
    login = os.getenv("WORDKEEPER_LOGIN", "").strip()
    pwd = os.getenv("WORDKEEPER_PASSWORD", "").strip()
    if not login or not pwd:
        raise RuntimeError(
            f"Нет WORDKEEPER_LOGIN/WORDKEEPER_PASSWORD в {CONFIG_DIR / '.env'} — "
            "они нужны для браузерного режима (парсинг фраз из Wordstat)")
    return login, pwd
