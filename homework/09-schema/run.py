"""Local lesson 09: inspect real crawler snapshots without further HTTP requests."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from parser import extract_all_schemas
from validator import validate_schema
from exporter import save_schema_report

if sys.platform=='win32':
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):
            stream.reconfigure(encoding='utf-8',errors='replace')


def check_snapshot(record, cache_dir):
    url=record['url']
    base={'url':url,'status_code':record.get('status_code',0),'type':'—','valid':False,
          'required_missing':'','recommended_coverage':'—'}
    if record.get('error') or not 200<=record.get('status_code',0)<300:
        return [{**base,'status':'HTTP неуспешен'}]
    html_path=Path(cache_dir)/(hashlib.md5(url.encode('utf-8')).hexdigest()+'.html')
    if not html_path.is_file():
        return [{**base,'status':'Нет сохранённого HTML'}]
    errors=[]
    objects=extract_all_schemas(html_path.read_text(encoding='utf-8'),errors=errors)
    rows=[{**validate_schema(obj),'url':url,'status_code':base['status_code']} for obj in objects]
    if errors:
        rows.append({**base,'status':'Ошибка JSON-LD','note':'; '.join(errors)})
    if not rows:
        rows=[{**base,'status':'Нет разметки'}]
    return rows


def main():
    ap=argparse.ArgumentParser(description='Schema.org по сохранённому обходу: проверка полей локального справочника')
    ap.add_argument('--crawl-report',required=True,help='JSON-отчёт проверенного краулера')
    ap.add_argument('--cache-dir',required=True,help='Папка HTML-кэша соответствующего домена')
    ap.add_argument('--output',required=True,help='Новый XLSX-отчёт')
    ap.add_argument('--only-url',action='append',default=[],
                    help='Проверить только указанный URL из отчёта (можно повторять)')
    args=ap.parse_args()
    output=Path(args.output)
    if output.exists() or output.with_suffix('.json').exists():
        ap.error('Выходной файл уже существует; выберите новое имя.')
    source=Path(args.crawl_report)
    if not source.is_file() or not Path(args.cache_dir).is_dir():
        ap.error('Нужен сохранённый отчёт краулера и его HTML-кэш.')
    records=json.loads(source.read_text(encoding='utf-8'))
    if args.only_url:
        requested=set(args.only_url)
        records=[record for record in records if record.get('url') in requested]
        found={record.get('url') for record in records}
        missing=sorted(requested-found)
        if missing:
            ap.error('URL отсутствуют в исходном обходе: '+', '.join(missing))
    results=[]
    for record in records:
        results.extend(check_snapshot(record,args.cache_dir))
    if not results:
        ap.error('Исходный обход не содержит страниц; пустой отчёт не создаётся.')
    save_schema_report(results,output)
    kb=Path(__file__).parent/'knowledge_base'/'schema_kb.json'
    metadata={'crawl_report':str(source.resolve()),'crawl_report_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
              'network_requests':0,'kb_meta':json.loads(kb.read_text(encoding='utf-8')).get('_meta'),
              'interpretation':'Author snapshot field checks only; not a current Google/Yandex product validation or rich-result guarantee.',
              'rows':results}
    output.with_suffix('.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'[OK] Проверено сохранённых URL: {len(records)}; строк объектов/состояний: {len(results)}; новых запросов: 0')
    return 1 if any(r['status'] in ('Нет сохранённого HTML','Ошибка JSON-LD','HTTP неуспешен') for r in results) else 0


if __name__=='__main__':
    sys.exit(main())
