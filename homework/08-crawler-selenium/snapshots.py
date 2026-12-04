"""Offline snapshot review. It never launches a browser or fetches a URL."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from seo import extract_page

KINDS = {'http_snapshot', 'rendered_dom'}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _url(value):
    parsed = urlsplit(value)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Expected a public HTTP(S) source URL without credentials')
    return value


def analyze_manifest(manifest_path, max_pages=50, xpath_map=None):
    manifest_path = Path(manifest_path).resolve(strict=True)
    doc = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
    if not isinstance(max_pages, int) or not 1 <= max_pages <= 1000:
        raise ValueError('max_pages must be 1..1000')
    if not isinstance(doc, dict) or doc.get('schema_version') != 1 or not isinstance(doc.get('snapshots'), list) or not doc['snapshots']:
        raise ValueError('Expected schema_version=1 and a non-empty snapshots list')
    if len(doc['snapshots']) > max_pages:
        raise ValueError('Snapshot count exceeds the explicit page limit; nothing was truncated')
    rows, seen = [], set()
    for entry in doc['snapshots']:
        url = _url(entry['url'])
        if url in seen:
            raise ValueError('Duplicate URL in snapshot manifest')
        seen.add(url)
        kind = entry.get('source_kind')
        if kind not in KINDS or not entry.get('captured_at'):
            raise ValueError('Each entry requires source_kind and captured_at')
        captured = datetime.fromisoformat(entry['captured_at'])
        if captured.tzinfo is None:
            raise ValueError('captured_at must include a timezone')
        if kind == 'rendered_dom' and not entry.get('renderer'):
            raise ValueError('Rendered DOM requires the actual renderer name')
        path = Path(entry['html_file'])
        if not path.is_absolute():
            path = manifest_path.parent / path
        path = path.resolve(strict=True)
        if path.suffix.lower() not in ('.html', '.htm') or path.stat().st_size > 5 * 1024 * 1024:
            raise ValueError('Expected HTML snapshot <=5MiB')
        digest = sha256(path)
        if digest != entry.get('html_sha256'):
            raise ValueError('Snapshot hash mismatch')
        status = entry.get('status_code')
        if status is not None and (type(status) is not int or not 100 <= status <= 599):
            raise ValueError('Invalid HTTP status')
        if status is not None and not entry.get('http_evidence'):
            raise ValueError('An HTTP status requires its evidence source')
        html = path.read_text(encoding='utf-8')
        final_url = _url(entry.get('final_url') or url)
        row = extract_page(html, final_url, status_code=status,
                           content_type=entry.get('content_type', ''),
                           x_robots=entry.get('x_robots_tag', ''), html_file=str(path),
                           xpath_map=xpath_map, robots_blocked=entry.get('robots_blocked') is True)
        row.update(url=url, final_url=final_url,
                   source_kind=kind, renderer=entry.get('renderer'),
                   captured_at=entry['captured_at'], html_sha256=digest,
                   http_evidence=entry.get('http_evidence'),
                   robots_status='blocked' if entry.get('robots_blocked') is True else ('allowed' if entry.get('robots_blocked') is False else 'unknown'))
        # A DOM cannot prove the main HTTP response, X-Robots-Tag or robots policy.
        # Keep explicit negative observations but never promote missing evidence to Yes.
        if status is None or entry.get('robots_blocked') is None or not entry.get('headers_observed', False):
            if row['indexable'] != 'Нет':
                row['indexable'] = 'Неизвестно'
                row['indexability_status'] = 'Missing HTTP/headers/robots evidence; DOM alone is insufficient'
        rows.append(row)
    return {'schema_version':1, 'created_at':datetime.now(timezone.utc).isoformat(),
            'input_manifest':str(manifest_path), 'input_sha256':sha256(manifest_path),
            'network_requests':0, 'browser_started':False,
            'scope':'Saved snapshots only; not a live crawl or an index inclusion check',
            'rows':rows}


def write_new_json(path, payload):
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation: a previous result can never be silently overwritten.
    with path.open('x', encoding='utf-8') as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')

