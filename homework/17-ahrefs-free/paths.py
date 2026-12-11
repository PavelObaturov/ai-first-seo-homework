# -*- coding: utf-8 -*-
"""Пути и конфиг скилла ahrefs-free (бесплатный Domain Rating от Ahrefs).

Скилл спрашивает у Ahrefs один-единственный показатель — Domain Rating,
силу ссылочного профиля домена по логарифмической шкале 0-100. Больше
бесплатный доступ не даёт ничего: ни беклинков, ни доноров, ни трафика.

    data/ahrefs-free/
        dr.db        кэш DR по доменам + локальная копия топ-1М
        reports/     xlsx по прогонам с --xlsx

ПОЧЕМУ КЭШ ОБЯЗАТЕЛЕН. Эндпоинт бесплатный, юниты не тратит, но общий
лимит APIv3 — 60 запросов в минуту на аккаунт, и он один на все скиллы,
которые ходят в тот же ключ. DR же меняется медленно: это накопленный
ссылочный вес, а не позиция в выдаче. Поэтому ответ живёт в кэше
30 дней (DR_TTL_DAYS).

ПОЧЕМУ ОТДЕЛЬНАЯ ТАБЛИЦА ТОП-1М. Второй бесплатный эндпоинт отдаёт весь
топ-миллион доменов по DR — до 250 000 строк за запрос, четыре запроса
на всё. Выкачанный один раз, он отвечает про сильные домены мгновенно и
без сети. Но список обрывается на DR 45: это фильтр «сильный или нет»,
а не справочник.
"""
from __future__ import annotations

import os
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent          # плоская структура урока
SRC_DIR = SKILL_DIR
PROJECT_ROOT = SKILL_DIR.parents[1]                  # корень проекта

# Конфиг лежит в configs/ahrefs/, а не configs/ahrefs-free/: ключ выдан
# на аккаунт Ahrefs, а не на скилл, и соседние скиллы (линкбилдинг,
# оценка доноров) читают тот же файл.
CONFIG_DIR = Path(os.environ.get("AHREFS_CONFIG")
                  or PROJECT_ROOT / "configs" / "ahrefs")
ENV_FILE = CONFIG_DIR / ".env"

DATA_ROOT = Path(os.environ.get("AHREFS_FREE_DATA")
                 or PROJECT_ROOT / "data" / "ahrefs-free")

# Сколько дней ответ считается свежим. DR — накопленный ссылочный вес,
# за месяц он сдвигается на единицы только у растущих молодых сайтов.
DR_TTL_DAYS = int(os.environ.get("AHREFS_DR_TTL_DAYS") or 30)


def load_env() -> str | None:
    """Кладёт переменные из .env в окружение. Возвращает путь, если нашёл.

    Разбираем файл сами, без python-dotenv: лишняя зависимость ради трёх
    строк, а BOM от Windows-редакторов нужно обрабатывать в любом случае —
    иначе первая переменная файла читается с невидимым префиксом в имени.
    """
    if not ENV_FILE.exists():
        return None
    for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))
    return str(ENV_FILE)


def db_file() -> Path:
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    return DATA_ROOT / "dr.db"


def report_dir() -> Path:
    d = DATA_ROOT / "reports"
    d.mkdir(parents=True, exist_ok=True)
    return d
