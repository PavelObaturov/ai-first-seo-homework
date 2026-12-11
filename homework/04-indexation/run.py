"""Course lesson 04 working copy: evidence comparison and bounded inspection."""
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import sys
import pandas as pd

from sources import input_urls, gsc_snapshot, yandex_snapshot
from sitemap import load_sitemap, fetch_public
from robots import Robots
from analyzer import analyze_engine
from webmaster_checker import inspect_urls

BASE=Path(__file__).resolve().parents[2]

def main():
    ap=argparse.ArgumentParser(description='Read saved SEO evidence; optionally inspect own URLs in Google')
    ap.add_argument('--input',required=True)
    ap.add_argument('--domain',required=True)
    ap.add_argument('--as-of',required=True)
    ap.add_argument('--engines',default='google,yandex')
    ap.add_argument('--gsc-snapshot')
    ap.add_argument('--yandex-snapshot')
    ap.add_argument('--limit',type=int,default=50)
    ap.add_argument('--sitemap',help='Explicit public same-host HTTPS metadata fetch, up to 10 maps')
    ap.add_argument('--fetch-robots',action='store_true')
    ap.add_argument('--inspect-google',type=int,default=0,help='Explicit readonly inspections, 0 to 50')
    ap.add_argument('--gsc-config',default=str(BASE/'configs/gsc'))
    ap.add_argument('--inspection-cache',help='Private dated URL Inspection checkpoint')
    ap.add_argument('--output',required=True)
    args=ap.parse_args()
    engines=list(dict.fromkeys(e.strip() for e in args.engines.split(',')))
    if any(e not in ('google','yandex') for e in engines) or not engines:
        ap.error('Only google,yandex are supported')
    if not 1<=args.limit<=10000 or not 0<=args.inspect_google<=50:
        ap.error('limit must be 1..10000; inspect-google must be 0..50')
    if args.inspect_google and 'google' not in engines:
        ap.error('Google inspections require the google engine')
    try: date.fromisoformat(args.as_of)
    except ValueError: ap.error('as-of must be an ISO date')
    if args.domain!=args.domain.lower() or any(c in args.domain for c in '/:@'):
        ap.error('domain must be an exact lowercase hostname')
    out=Path(args.output)
    if out.suffix.lower()!='.xlsx': ap.error('Output must be XLSX')
    if out.exists() or out.with_suffix('.json').exists():
        ap.error('Output exists; choose a new filename')
    # Validate all local inputs before network access.
    urls,input_meta=input_urls(args.input,args.domain,args.limit)
    known={}; meta={'input':input_meta,'as_of':args.as_of,'domain':args.domain,
                   'paid_requests':0,'webmaster_analytics_reloaded':False}
    for engine,path in [('google',args.gsc_snapshot),('yandex',args.yandex_snapshot)]:
        if engine not in engines: continue
        if not path: ap.error(engine+' snapshot required')
        known[engine],meta[engine]=(gsc_snapshot if engine=='google' else yandex_snapshot)(path,args.domain)
    source_dir=out.parent/(out.stem+'_sources')
    if source_dir.exists(): ap.error('Source snapshot directory exists; choose a new output basename')
    source_dir.mkdir(parents=True)
    sitemap_set=None; sitemap_meta={'complete':False,'not_requested':True}
    if args.sitemap:
        sitemap_set,sitemap_meta=load_sitemap(args.sitemap,args.domain,save_dir=source_dir)
    meta['sitemap']=sitemap_meta
    robots_text=None; meta['robots']={'status':'not_requested'}
    if args.fetch_robots:
        try:
            raw=fetch_public('https://'+args.domain+'/robots.txt',args.domain,max_bytes=512000)
            (source_dir/'robots.txt').write_bytes(raw)
            robots_text=raw.decode('utf-8-sig')
            meta['robots']={'status':'received','path':str(source_dir/'robots.txt')}
        except Exception:
            meta['robots']={'status':'unavailable','meaning':'No allow/block conclusion'}
    inspection={}
    if args.inspect_google:
        selected=urls[:args.inspect_google]
        checkpoint=Path(args.inspection_cache) if args.inspection_cache else out.with_name(out.stem+'_inspection.json')
        inspection,meta['google_inspection']=inspect_urls(selected,'sc-domain:'+args.domain,
                                                         args.gsc_config,checkpoint,args.as_of)
    sheets={}
    for engine in engines:
        sheets['Google' if engine=='google' else 'Яндекс']=analyze_engine(
            engine,urls,known[engine],meta[engine],sitemap_set=sitemap_set,
            sitemap_complete=sitemap_meta['complete'],inspection=inspection,
            robots=Robots(robots_text,'Googlebot' if engine=='google' else 'Yandex'))
    out.parent.mkdir(parents=True,exist_ok=True)
    with pd.ExcelWriter(out,engine='openpyxl') as writer:
        for sheet,rows in sheets.items():
            pd.DataFrame(rows).to_excel(writer,sheet_name=sheet,index=False)
            ws=writer.sheets[sheet]; ws.freeze_panes='B2'; ws.auto_filter.ref=ws.dimensions
            for column in ws.columns:
                values=[str(c.value or '') for c in list(column)[:51]]
                width=max([len(s) for s in values]+[10])+2
                ws.column_dimensions[column[0].column_letter].width=min(width,70)
    result={'metadata':meta,'sheets':sheets,'limitations':[
        'Bounded input list, not a complete site audit.',
        'Historic GSC impressions are not current indexing status.',
        'Absence from Yandex samples does not prove absence from index.',
        'Sitemap absence does not prove an orphan page.',
        'Robots rules restrict crawling; they do not prove index removal.',
        'Google URL Inspection reports the indexed version, not a live URL test.',
        'Paid SERP modes are deferred and disabled.'
    ]}
    out.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    for name,rows in sheets.items():
        print(name,len(rows),dict(Counter(r['статус_индексации'] for r in rows)))
    print('Saved:',out)
    return 0

if __name__=='__main__':
    if sys.platform=='win32':
        sys.stdout.reconfigure(encoding='utf-8',errors='replace')
        sys.stderr.reconfigure(encoding='utf-8',errors='replace')
    try: sys.exit(main())
    except Exception as error:
        print('[ERROR] '+type(error).__name__+': operation not completed; inspect source/checkpoint status, no secret output.')
        sys.exit(1)
