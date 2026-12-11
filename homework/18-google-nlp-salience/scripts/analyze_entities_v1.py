"""Extract all entities and salience with Google Natural Language API v1."""

from __future__ import annotations

import argparse
import json
import hashlib
import math
from datetime import datetime,timezone
import os
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
language_v1 = None  # SDK imported only for an explicitly requested live analysis


SKILL_ROOT = Path(__file__).resolve().parents[1]


def configure_utf8_output() -> None:
    """Keep Russian JSON and errors readable in Windows terminals."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def load_skill_environment() -> None:
    """Load the private skill environment and resolve relative key paths."""
    config=SKILL_ROOT.parents[1]/'configs'/'google-nlp'
    load_dotenv(config/'.env')

    credentials = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if credentials and not Path(credentials).is_absolute():
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(
            (config / credentials).resolve()
        )


def sdk():
    global language_v1
    if language_v1 is None:
        try:from google.cloud import language_v1 as imported
        except ImportError:raise RuntimeError('Cloud SDK is not installed; local planning/JSON processing remains available') from None
        language_v1=imported
    return language_v1


def input_plan(text,language='ru'):
    if not text.strip():raise ValueError('Текст для анализа пуст.')
    return {'mode':'local_plan_only','api_version':'v1','language':language,'network_requests':0,
            'unicode_characters':len(text),'utf8_bytes':len(text.encode('utf-8')),
            'estimated_entity_analysis_units':math.ceil(len(text)/1000),
            'sha256':hashlib.sha256(text.encode('utf-8')).hexdigest(),
            'destination':'Google Cloud Natural Language API',
            'billing':'Units by 1000 Unicode characters; account free tier and price not established'}


def validate_saved_response(data):
    if data.get('api_version')!='v1' or not isinstance(data.get('entities'),list):
        raise ValueError('Нужен сохранённый ответ v1 с entities')
    if data.get('entities_count')!=len(data['entities']):raise ValueError('entities_count не совпадает с массивом')
    for item in data['entities']:
        if not isinstance(item.get('name'),str) or not isinstance(item.get('type'),str):raise ValueError('Некорректное имя/тип сущности')
        value=float(item.get('salience',float('nan')))
        if not math.isfinite(value) or not 0<=value<=1:raise ValueError('Salience отсутствует или вне диапазона0..1')
        if not isinstance(item.get('mentions'),list):raise ValueError('mentions должен быть массивом')
    return data


def message_field_is_set(message: Any, field_name: str) -> bool:
    """Check presence of an optional protobuf message field."""
    try:
        return bool(message._pb.HasField(field_name))
    except (AttributeError, ValueError):
        return False


def sentiment_to_dict(message: Any) -> dict[str, float] | None:
    """Serialize sentiment only if Google populated it."""
    if not message_field_is_set(message, "sentiment"):
        return None

    return {
        "magnitude": float(message.sentiment.magnitude),
        "score": float(message.sentiment.score),
    }


def mention_to_dict(mention: language_v1.EntityMention) -> dict[str, Any]:
    """Serialize every v1 EntityMention field."""
    sdk()
    return {
        "text": {
            "content": mention.text.content,
            "begin_offset": int(mention.text.begin_offset),
        },
        "type": language_v1.EntityMention.Type(mention.type_).name,
        "sentiment": sentiment_to_dict(mention),
    }


def entity_to_dict(entity: language_v1.Entity) -> dict[str, Any]:
    """Serialize every v1 Entity field, including document salience."""
    sdk()
    return {
        "name": entity.name,
        "type": language_v1.Entity.Type(entity.type_).name,
        "metadata": dict(entity.metadata),
        "salience": float(entity.salience),
        "mentions": [mention_to_dict(mention) for mention in entity.mentions],
        "sentiment": sentiment_to_dict(entity),
    }


def analyze_entities(
    text: str,
    language: str | None = "ru",
    timeout: float = 30.0,
    execute: bool = False,
    max_units: int = 5,
) -> dict[str, Any]:
    """Submit one complete document to Google NLP v1."""
    plan=input_plan(text,language)
    if not execute:raise RuntimeError('Передача текста в Cloud выключена; нужен явный --execute')
    if plan['estimated_entity_analysis_units']>max_units:raise ValueError('Документ превышает заданный бюджет единиц')
    if not 1<=timeout<=60:raise ValueError('timeout должен быть 1..60')
    sdk()
    credentials=os.getenv('GOOGLE_APPLICATION_CREDENTIALS')
    if not credentials or not Path(credentials).is_file():raise RuntimeError('Нужен явно настроенный сервисный аккаунт для NLP')
    document: dict[str, Any] = {
        "content": text,
        "type_": language_v1.Document.Type.PLAIN_TEXT,
    }
    if language:
        document["language"] = language

    client = language_v1.LanguageServiceClient()
    response = client.analyze_entities(
        request={
            "document": document,
            # UTF32 offsets correspond to Python Unicode string indexes.
            "encoding_type": language_v1.EncodingType.UTF32,
        },
        timeout=timeout,
        retry=None,
    )

    entities = [entity_to_dict(entity) for entity in response.entities]
    entities.sort(key=lambda item: item["salience"], reverse=True)

    return {
        "api_version": "v1",
        "language": response.language,
        "encoding_type": "UTF32",
        "entities_count": len(entities),
        "entities": entities,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Извлекает все сущности через Google Natural Language API v1 "
            "с обязательным полем salience."
        )
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--text", help="Текст для анализа.")
    source.add_argument("--file", type=Path, help="Путь к текстовому файлу.")
    parser.add_argument(
        "--input-encoding",
        default="utf-8",
        help="Кодировка входного файла (по умолчанию: utf-8).",
    )
    parser.add_argument(
        "--language",
        default="ru",
        help="Код языка или auto для автоопределения (по умолчанию: ru).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Таймаут запроса в секундах (по умолчанию: 60).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Путь для JSON; без параметра результат выводится в stdout.",
    )
    return parser


def read_input(args: argparse.Namespace, parser: argparse.ArgumentParser) -> str:
    if args.text is not None:
        return args.text
    if args.file is not None:
        return args.file.read_text(encoding=args.input_encoding)
    if not sys.stdin.isatty():
        return sys.stdin.read()

    parser.error("Передайте --text, --file или текст через stdin.")


def main(argv=None) -> int:
    configure_utf8_output()
    parser = build_parser()
    parser.add_argument('--execute',action='store_true',help='Передать конкретный текст Google Cloud после согласования')
    parser.add_argument('--max-units',type=int,default=5)
    args = parser.parse_args(argv)

    try:
        text = read_input(args, parser)
        language = None if args.language.lower() == 'auto' else args.language
        plan=input_plan(text,language)
        if not args.execute:
            print(json.dumps(plan,ensure_ascii=False,indent=2));return 0
        if not args.output:parser.error('С --execute нужен новый --output JSON')
        if args.output.exists():raise ValueError('Output существует; выберите новое имя')
        load_skill_environment()
        result = analyze_entities(text, language=language, timeout=args.timeout,execute=True,max_units=args.max_units)
        result['input_metadata']={**plan,'mode':'one_document_sent_to_cloud','network_requests':1,
                                  'created_at':datetime.now(timezone.utc).isoformat()}
        json_output = json.dumps(result, ensure_ascii=False, indent=2)

        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open('x',encoding='utf-8') as stream:stream.write(json_output+'\n')
            print(f"Сохранено сущностей: {result['entities_count']} -> {args.output}")
        else:
            print(json_output)
        return 0
    except Exception as error:
        print(f'Ошибка: {str(error) if isinstance(error,(ValueError,RuntimeError)) else type(error).__name__}',file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
