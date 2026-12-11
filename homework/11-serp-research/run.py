"""Build an exact-page query core and publish a scored report from saved SERP responses."""
import argparse
import hashlib
import json
import sys
from types import SimpleNamespace
from pathlib import Path

from core import build_core, collect_sources, manual_queries, saved_gsc_page_queries, validate_url
from zones import extract_zones
from semantic import check_keywords_in_text


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',required=True)
    parser.add_argument('--saved-gsc',type=Path)
    parser.add_argument('--collect-gsc',action='store_true',help='One exact-page read using the existing readonly connection')
    parser.add_argument('--gsc-config',type=Path,default=Path(__file__).resolve().parents[2]/'configs/gsc')
    parser.add_argument('--site')
    parser.add_argument('--start-date')
    parser.add_argument('--end-date')
    parser.add_argument('--gsc-row-limit',type=int,default=1000)
    parser.add_argument('--keywords',type=Path)
    parser.add_argument('--html-file',type=Path)
    parser.add_argument('--page-manifest',type=Path,help='Snapshot manifest with URL/path/SHA256; required with --html-file')
    parser.add_argument('--top',type=int,default=50)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--prepared-input',type=Path,help='Saved core+page result or a previous snapshot core.json')
    parser.add_argument('--core-from-snapshot',nargs='?',const='AUTO',help='Previous snapshot directory, or auto-select the latest run; never calls APIs')
    parser.add_argument('--report-dir',type=Path,help='New directory for HTML/MD/XLSX/JSON report')
    parser.add_argument('--saved-webmaster',type=Path)
    parser.add_argument('--collect-webmaster',action='store_true',help='One readonly QUERY request with exact URL filter')
    parser.add_argument('--webmaster-config',type=Path,default=Path(__file__).resolve().parents[2]/'configs/webmaster/.env')
    parser.add_argument('--host')
    parser.add_argument('--webmaster-row-limit',type=int,default=500)
    parser.add_argument('--serp-bundle',type=Path)
    parser.add_argument('--engine',choices=['google','yandex','both'],default='both')
    parser.add_argument('--allow-fixture',action='store_true')
    parser.add_argument('--previous',type=Path)
    parser.add_argument('--no-previous',action='store_true',help='Do not compare this run with an older snapshot')
    parser.add_argument('--no-snapshot',action='store_true')
    parser.add_argument('--collect-live-serp',action='store_true',help='Explicitly collect bounded live XMLRiver responses before publishing')
    parser.add_argument('--live-output-dir',type=Path,help='New directory for raw XML and the saved provider bundle')
    parser.add_argument('--vault-app',type=Path,default=Path(r'D:\Проект SEO\app'))
    parser.add_argument('--max-cost',type=float,default=3.0)
    parser.add_argument('--workers',type=int,default=4)
    args=parser.parse_args(argv)
    try:
        validate_url(args.url)
        if args.report_dir:
            if args.core_from_snapshot:
                if args.prepared_input or args.saved_webmaster or args.collect_gsc or args.collect_webmaster:
                    raise ValueError('Frozen core cannot be mixed with fresh source inputs')
                if args.core_from_snapshot=='AUTO':
                    from snapshot import previous_run
                    previous=previous_run(args.report_dir.resolve().parent,args.url)
                    if not previous:
                        raise ValueError('No previous snapshot for this URL')
                    args.prepared_input=previous.parent/'core.json'
                else:
                    args.prepared_input=Path(args.core_from_snapshot)/'core.json'
            if args.prepared_input is None:
                raise ValueError('--report-dir requires --prepared-input; no hidden API calls')
            if args.collect_gsc or args.collect_webmaster:
                raise ValueError('Report mode only uses saved inputs; collect to --output separately')
            live_requests=0
            live_cost=0.0
            if args.collect_live_serp:
                if not args.live_output_dir or not args.html_file or not args.page_manifest:
                    raise ValueError('--collect-live-serp requires --live-output-dir, --html-file and --page-manifest')
                from xmlriver_live import collect as collect_live_serp
                live_dir,failures,live_cost=collect_live_serp(SimpleNamespace(
                    prepared_input=args.prepared_input,page_html=args.html_file,page_manifest=args.page_manifest,
                    output_dir=args.live_output_dir,vault_app=args.vault_app,top=args.top,
                    workers=args.workers,max_cost=args.max_cost))
                if failures:
                    raise RuntimeError(f'Live SERP collection has {failures} failed responses; report not published')
                args.prepared_input=live_dir/'prepared_input.json'
                args.serp_bundle=live_dir/'serp_bundle.json'
                live_requests=args.top*2
            from pipeline import prepare,publish_report
            from reporting_runtime import export_xlsx
            engines=('google','yandex') if args.engine=='both' else (args.engine,)
            result,html=prepare(args.url,args.prepared_input,args.saved_webmaster,args.serp_bundle,engines,args.allow_fixture)
            result['new_network_requests']=live_requests
            result['paid_requests']=live_requests
            if live_requests:
                result['live_collection_estimated_cost']=live_cost
            target=publish_report(result,html,args.report_dir,False if args.no_previous else args.previous,args.no_snapshot,export_xlsx)
            print(json.dumps({'saved':str(target),'new_network_requests':live_requests,'paid_requests':live_requests,'estimated_cost':live_cost,'engines':list(engines)},ensure_ascii=False))
            return 0
        if args.output is None:
            print(json.dumps({'mode':'local_plan','network_requests':0,
                              'next':'Provide saved joint GSC rows or manual TXT and --output NEW.json. No paid SERP or scoring is enabled.'},ensure_ascii=False,indent=2))
            return 0
        if args.output.suffix.lower() != '.json' or args.output.exists():
            raise ValueError('Output must be a new JSON file')
        providers={}
        if args.collect_gsc:
            if args.saved_gsc or not args.site or not args.start_date or not args.end_date:
                raise ValueError('--collect-gsc requires --site and dates; cannot be combined with --saved-gsc')
            from gsc_page import collect_gsc, page_request
            page_request(args.url,args.start_date,args.end_date,args.gsc_row_limit)
            providers['gsc']=lambda: collect_gsc(args.gsc_config,args.site,args.url,args.start_date,args.end_date,args.gsc_row_limit)
        if args.saved_gsc:
            providers['gsc']=lambda: saved_gsc_page_queries(args.saved_gsc,args.url)
        if args.collect_webmaster:
            if args.saved_webmaster or not args.host:
                raise ValueError('--collect-webmaster requires --host and cannot use --saved-webmaster')
            from webmaster_page import collect_webmaster,request_body
            request_body(args.url,args.webmaster_row_limit)
            providers['webmaster']=lambda: collect_webmaster(args.webmaster_config,args.url,args.host,args.webmaster_row_limit)
        elif args.saved_webmaster:
            def saved_webmaster():
                data=json.loads(args.saved_webmaster.read_text(encoding='utf-8'))
                if data.get('source')!='webmaster' or data.get('provenance',{}).get('exact_page')!=args.url:
                    raise ValueError('Webmaster source does not establish this exact URL')
                return data
            providers['webmaster']=saved_webmaster
        if args.keywords:
            providers['manual']=lambda: manual_queries(args.keywords)
        outcomes=collect_sources(providers)
        for source in outcomes.values():
            if source.get('message'):
                print(source['message'],file=sys.stderr)
        core=build_core(args.url,outcomes,args.top)
        core['network_requests']=(outcomes.get('gsc',{}).get('provenance',{}).get('searchanalytics_requests',0) if args.collect_gsc else 0)+(outcomes.get('webmaster',{}).get('provenance',{}).get('query_analytics_requests',0) if args.collect_webmaster else 0)
        core['mode']='page_filtered_api_and_saved_page' if args.collect_gsc else 'saved_inputs_only'
        if args.collect_gsc:
            core['limitations'][0]='Bounded exact-page GSC input; the API does not guarantee all queries.'
        result=dict(stage='core_and_saved_page_only',core=core,
                    missing=['Fresh engine/region-specific SERP','Verified exact-page Webmaster source',
                             'Full15checks/scoring/Excel/recommendations/history are not implemented'])
        if args.html_file:
            # URL association requires a snapshot entry with a verified SHA, not just a caller label.
            if args.page_manifest is None:
                raise ValueError('--page-manifest is required for saved HTML provenance')
            manifest=json.loads(args.page_manifest.read_text(encoding='utf-8'))
            matching=[entry for entry in manifest.get('snapshots',[]) if entry.get('url')==args.url and entry.get('final_url',args.url)==args.url]
            if manifest.get('schema_version') != 1 or len(matching) != 1:
                raise ValueError('Snapshot manifest does not establish this exact URL')
            metadata=matching[0]
            snapshot_file=Path(metadata['html_file'])
            if not snapshot_file.is_absolute():
                snapshot_file=args.page_manifest.parent/snapshot_file
            if snapshot_file.resolve() != args.html_file.resolve():
                raise ValueError('HTML file does not match the manifest path')
            sha=hashlib.sha256(args.html_file.read_bytes()).hexdigest()
            if sha != metadata['html_sha256']:
                raise ValueError('Snapshot SHA256 mismatch')
            if args.html_file.stat().st_size > 5*1024*1024:
                raise ValueError('HTML snapshot exceeds5MiB')
            html=args.html_file.read_text(encoding='utf-8')
            zones=extract_zones(html,clean=True)
            result['page']=dict(html_file=str(args.html_file.resolve()),
                                sha256=sha,
                                captured_at=metadata.get('captured_at'),source_kind=metadata['source_kind'],
                                zones=zones,
                                phrase_checks=check_keywords_in_text(zones['body'],[q['query'] for q in core['queries']],strip_stop=False),
                                limitations='HTML tag cleanup is a heuristic. Lemmatized phrase presence is not semantic completeness or SEO impact.')
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with args.output.open('x',encoding='utf-8') as stream:
            json.dump(result,stream,ensure_ascii=False,indent=2,allow_nan=False)
        print(json.dumps({'saved':str(args.output),'queries':core['selected'],'searchanalytics_requests':core['network_requests']},ensure_ascii=False))
        return 0
    except (ValueError,OSError,KeyError,TypeError,RuntimeError) as error:
        print(f'[ERROR] {error}',file=sys.stderr)
        return 1


if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
