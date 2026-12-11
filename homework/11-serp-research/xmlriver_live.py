"""Bounded live XMLRiver collection for a prepared exact-page query core.

Credentials are read from the encrypted local SEO-program vault and are never
written to the response bundle.  Every successful provider response is saved
as immutable raw XML with a SHA-256 digest for the offline reporting stage.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import requests

from core import build_core
from serp_parse import parse_serp


ENDPOINTS = {
    "yandex": ("https://xmlriver.com/search_yandex/xml", {"lr": "213", "lang": "ru", "domain": "ru"}),
    "google": ("https://xmlriver.com/search/xml", {"loc": "1011969", "country": "2643", "lr": "ru", "domain": "143"}),
}
GEOS = {
    "yandex": {"region": "213"},
    "google": {"loc": "1011969", "country": "2643", "language": "ru"},
}
TEMPORARY_CODES = {"20", "21", "22", "23", "24", "101", "110", "111", "202", "500"}


def _load_modules(app_dir: Path):
    resolved = str(app_dir.resolve(strict=True))
    if resolved not in sys.path:
        sys.path.insert(0, resolved)
    import vault  # type: ignore
    import xmlriver  # type: ignore
    return vault, xmlriver


def _provider_error(content: bytes):
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return None
    node = root if root.tag == "error" else root.find(".//error")
    return node.get("code", "unknown") if node is not None else None


def _request(fields: dict, engine: str, query: str, attempts: int = 3):
    endpoint, geo = ENDPOINTS[engine]
    params = {
        **geo,
        "user": fields["user_id"],
        "key": fields["api_key"],
        "query": query,
        "device": "desktop",
        "page": 0 if engine == "yandex" else 1,
        "groupby": 10,
        "highlights": 1,
    }
    if engine == "google":
        params["nfpr"] = 1
    for attempt in range(1, attempts + 1):
        try:
            response = requests.get(endpoint, params=params, timeout=(8, 80), allow_redirects=False)
        except requests.RequestException as error:
            # The exception can contain the credential-bearing URL, so do not stringify it.
            raise RuntimeError("Ответ XMLRiver потерян; автоматический повтор отключён") from error
        if response.status_code != 200:
            raise RuntimeError(f"XMLRiver HTTP {response.status_code}")
        code = _provider_error(response.content)
        if code in TEMPORARY_CODES and attempt < attempts:
            time.sleep(1.5 * attempt)
            continue
        if code and code != "15":
            raise RuntimeError(f"XMLRiver provider error {code}")
        # Code 15 is a confirmed empty result and is accepted by parse_serp.
        parse_serp(response.content, engine)
        return response.content
    raise RuntimeError("XMLRiver temporary error after bounded retries")


def _write_json_new(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)


def collect(args):
    prepared = json.loads(args.prepared_input.read_text(encoding="utf-8-sig"))
    old_core = prepared.get("core", prepared)
    if not old_core.get("url") or not old_core.get("source_status"):
        raise ValueError("Prepared input must contain a source-backed core")
    core = build_core(old_core["url"], old_core["source_status"], top=args.top, primary_source="webmaster")
    queries = [row["query"] for row in core["queries"]]
    if len(queries) != args.top:
        raise ValueError(f"Expected exactly {args.top} selected queries, received {len(queries)}")

    page_manifest = json.loads(args.page_manifest.read_text(encoding="utf-8-sig"))
    page = dict(page_manifest["page"])
    page_html = args.page_html.resolve(strict=True)
    if hashlib.sha256(page_html.read_bytes()).hexdigest() != page["sha256"]:
        raise ValueError("Page HTML does not match the supplied report manifest")
    page["html_file"] = str(page_html)

    vault, xmlriver = _load_modules(args.vault_app)
    fields = vault.get_connection("xmlriver")
    xmlriver.credentials(fields)
    info = xmlriver.account_info(fields)
    engines = ("google", "yandex")
    requests_planned = len(queries) * len(engines)
    estimated_cost = sum(float(info["cost"][engine]) * len(queries) / 1000 for engine in engines)
    balance = float(info["balance"])
    if estimated_cost > args.max_cost:
        raise ValueError(f"Estimated cost {estimated_cost:.3f} exceeds --max-cost {args.max_cost:.3f}")
    if estimated_cost > balance:
        raise ValueError("XMLRiver balance is below the bounded estimate")
    if any(not info.get("engine", {}).get(engine) for engine in engines):
        raise ValueError("Both Google and Yandex engines must be enabled")

    output_dir = args.output_dir.resolve()
    if output_dir.exists():
        raise FileExistsError("Output directory already exists")
    raw_dir = output_dir / "raw_xml"
    raw_dir.mkdir(parents=True)
    captured_at = datetime.now(timezone.utc).astimezone().isoformat()
    records = []

    def job(engine, index, query):
        content = _request(fields, engine, query)
        return engine, index, query, content

    futures = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for engine in engines:
            for index, query in enumerate(queries, 1):
                futures.append(pool.submit(job, engine, index, query))
        for future in as_completed(futures):
            try:
                engine, index, query, content = future.result()
                relative = Path("raw_xml") / f"{engine}_{index:03d}.xml"
                raw_path = output_dir / relative
                with raw_path.open("xb") as stream:
                    stream.write(content)
                records.append({
                    "engine": engine,
                    "keyword": query,
                    "captured_at": captured_at,
                    "complete": True,
                    "requested_depth": 10,
                    "geo": GEOS[engine],
                    "provider": "XMLRiver",
                    "raw_xml": [{"page": 1, "file": relative.as_posix(), "sha256": hashlib.sha256(content).hexdigest()}],
                })
            except Exception as error:
                # A failed future is associated below using its submitted metadata.
                submitted = futures.index(future)
                engine_index, query_index = divmod(submitted, len(queries))
                engine = engines[engine_index]
                query = queries[query_index]
                records.append({
                    "engine": engine,
                    "keyword": query,
                    "captured_at": captured_at,
                    "complete": False,
                    "requested_depth": 10,
                    "geo": GEOS[engine],
                    "provider": "XMLRiver",
                    "error": str(error),
                })

    order = {(engine, query): i for i, (engine, query) in enumerate((e, q) for e in engines for q in queries)}
    records.sort(key=lambda row: order[(row["engine"], row["keyword"])])
    failures = [row for row in records if row.get("error")]
    bundle = {
        "schema_version": 1,
        "dataset_kind": "saved_provider_response",
        "provider": "XMLRiver",
        "created_at": captured_at,
        "collection": {
            "requests_planned": requests_planned,
            "successful_responses": len(records) - len(failures),
            "failed_responses": len(failures),
            "estimated_cost": estimated_cost,
            "max_cost": args.max_cost,
            "balance_before": balance,
            "cost_units": "XMLRiver account units",
        },
        "records": records,
    }
    final_input = {
        "stage": "live_serp_ready",
        "core": core,
        "page": page,
        "limitations": [
            "GSC uses the latest saved exact-page export because its OAuth refresh token currently returns invalid_grant.",
            "Yandex Webmaster was collected live for the exact page on 2026-12-11.",
            "Page HTML is the latest verified crawler snapshot available locally and is not presented as a fresh fetch.",
        ],
    }
    _write_json_new(output_dir / "serp_bundle.json", bundle)
    _write_json_new(output_dir / "prepared_input.json", final_input)
    _write_json_new(output_dir / "collection_summary.json", {
        "queries": len(queries),
        "engines": list(engines),
        "successful_responses": len(records) - len(failures),
        "failed_responses": len(failures),
        "estimated_cost": estimated_cost,
        "balance_before": balance,
    })
    return output_dir, len(failures), estimated_cost


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared-input", type=Path, required=True)
    parser.add_argument("--page-html", type=Path, required=True)
    parser.add_argument("--page-manifest", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--vault-app", type=Path, default=Path(r"D:\Проект SEO\app"))
    parser.add_argument("--top", type=int, default=50, choices=range(1, 51))
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 9))
    parser.add_argument("--max-cost", type=float, default=3.0)
    args = parser.parse_args(argv)
    try:
        output, failures, cost = collect(args)
        print(json.dumps({"saved": str(output), "failed": failures, "estimated_cost": cost}, ensure_ascii=False))
        return 0 if failures == 0 else 2
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, json.JSONDecodeError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
