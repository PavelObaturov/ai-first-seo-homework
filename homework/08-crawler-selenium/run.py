"""Lesson 08: review saved HTML, plan a URL check, or render a local JS exercise."""
import argparse
import json
import sys
from pathlib import Path
from snapshots import analyze_manifest, write_new_json
from seo import parse_xpath_args


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from-manifest', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--max-pages', type=int, default=50)
    parser.add_argument('--xpath', action='append', default=[])
    parser.add_argument('--url', help='Page URL. Without --render, print only a local plan.')
    parser.add_argument('--render', action='store_true', help='Compare one HTTP page to its Chrome DOM')
    parser.add_argument('--scrolls', type=int, default=3)
    parser.add_argument('--wait', type=float, default=2, help='Seconds to settle after loading and each scroll')
    parser.add_argument('--demo-js', metavar='NEW_FOLDER', type=Path,
                        help='Run Chrome against a local JS catalogue and save three HTML snapshots')
    parser.add_argument('--driver', type=Path, help='Installed ChromeDriver for --demo-js or --render')
    args = parser.parse_args(argv)
    try:
        if args.demo_js or args.render:
            if args.demo_js and (not args.driver or args.url or args.from_manifest or args.output or args.xpath or args.render):
                parser.error('--demo-js needs --driver and its own new folder; use it as a separate mode')
            if args.render and (not args.url or not args.output or not args.driver or args.from_manifest or args.xpath):
                parser.error('--render requires --url, --driver and --output NEW_FOLDER')
            try:
                from practice_js import run_demo
                from selenium.common.exceptions import WebDriverException
            except ImportError as error:
                raise ValueError(f'Missing dependency for the JS exercise: {error.name}') from error
            try:
                if args.render:
                    from crawler import compare_url
                    result = compare_url(args.url, args.driver, args.output, args.scrolls, args.wait)
                else:
                    result = run_demo(args.driver, args.demo_js)
            except WebDriverException as error:
                print(f'[ERROR] Browser check failed: {error.msg}', file=sys.stderr)
                return 1
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.driver:
            parser.error('--driver is used with --demo-js or --render')
        if not args.from_manifest:
            print(json.dumps({'mode':'local_plan', 'url':args.url, 'network_requests':0,
                              'browser_started':False, 'next':'Use --from-manifest for saved HTML or --demo-js and --driver for a local browser exercise.'}, ensure_ascii=False, indent=2))
            return 0
        if not args.output or args.output.suffix.lower() != '.json':
            raise ValueError('Specify a new JSON output path')
        if args.output.exists():
            raise FileExistsError('Output already exists')
        result = analyze_manifest(args.from_manifest, args.max_pages, parse_xpath_args(args.xpath))
        write_new_json(args.output, result)
        print(json.dumps({'saved':str(args.output), 'snapshots':len(result['rows']), 'network_requests':0}, ensure_ascii=False))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f'[ERROR] {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
