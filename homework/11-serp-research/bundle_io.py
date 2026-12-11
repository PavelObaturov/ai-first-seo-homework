"""Reviewed saved-XML reader from local lesson011; no HTTP collection."""
import hashlib
import json
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from serp_parse import parse_serp

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_bundle(path):
    path = Path(path).resolve(strict=True)
    doc = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(doc, dict) or doc.get('schema_version') != 1 or doc.get('dataset_kind') not in ('test_fixture', 'saved_provider_response'):
        raise ValueError('Expected an explicit v1 response bundle with dataset_kind')
    records = doc.get('records')
    if not isinstance(records, list) or not 1 <= len(records) <= 1000:
        raise ValueError('Expected 1..1000 response records')
    result, seen, geos = [], set(), {}
    for record in records:
        engine = record.get('engine')
        kw = record.get('keyword', '').strip()
        if engine not in ('google', 'yandex') or not kw:
            raise ValueError('Each record needs engine and non-empty keyword')
        if (engine, kw) in seen:
            raise ValueError('Duplicate keyword within the same engine')
        seen.add((engine, kw))
        geo = record.get('geo')
        required = ('loc', 'country', 'language') if engine == 'google' else ('region',)
        if not isinstance(geo, dict) or any(not str(geo.get(key, '')).strip() for key in required):
            raise ValueError('Explicit engine-specific geo/language required')
        signature = json.dumps(geo, sort_keys=True)
        if engine in geos and geos[engine] != signature:
            raise ValueError('Different geographies/languages cannot be clustered together')
        geos[engine] = signature
        captured = datetime.fromisoformat(record['captured_at'])
        if captured.tzinfo is None:
            raise ValueError('Captured time needs a timezone')
        requested = record.get('requested_depth')
        if type(requested) is not int or not 1 <= requested <= 100:
            raise ValueError('requested_depth must be 1..100')
        if type(record.get('complete')) is not bool:
            raise ValueError('Explicit complete flag required')
        row = dict(record, keyword=kw, serp=None, state='error', parse_error=None)
        files = record.get('raw_xml', [])
        if not files:
            if not record.get('error'):
                raise ValueError('A record without XML must carry an explicit collection error')
            result.append(row)
            continue
        if not isinstance(files, list) or len(files) > (10 if engine == 'google' else 1):
            raise ValueError('Unexpected XML page list')
        merged = {'organic':[], 'features':{}}
        urls = set()
        try:
            for expected_page, file_record in enumerate(files, start=1):
                if file_record.get('page') != expected_page:
                    raise ValueError('XML pages must be contiguous and start at 1')
                raw_path = Path(file_record['file'])
                if not raw_path.is_absolute():
                    raw_path = path.parent / raw_path
                raw_path = raw_path.resolve(strict=True)
                if raw_path.stat().st_size > 10 * 1024 * 1024 or digest(raw_path) != file_record.get('sha256'):
                    raise ValueError('Raw XML size/hash mismatch')
                parsed = parse_serp(raw_path.read_bytes(), engine)
                if expected_page == 1:
                    merged['features'] = parsed['features']
                for item in parsed['organic']:
                    if item['url'] not in urls:
                        item['pos'] = len(merged['organic']) + 1
                        merged['organic'].append(item)
                        urls.add(item['url'])
        except ET.ParseError:
            row['parse_error'] = 'Malformed XML; not an empty SERP'
        except ValueError as error:
            if str(error).startswith(('Provider error', 'Not a provider response')):
                row['parse_error'] = str(error)
            else:
                raise
        else:
            row['serp'] = merged
            row['state'] = ('partial' if not record['complete'] else ('observed' if merged['organic'] else 'empty'))
        result.append(row)
    return doc['dataset_kind'], result
