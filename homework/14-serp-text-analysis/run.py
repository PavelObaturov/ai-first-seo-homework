"""Combine saved SERP text signals with an existing page text-analysis JSON."""
import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


def norm(value):
    return re.sub(r"\s+", " ", str(value or "").strip().lower().replace("ё", "е"))


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def page_frequency(page):
    report = page.get("report", {})
    result = {}
    for section in ("unigrams", "bigrams", "trigrams"):
        for row in report.get(section, []):
            phrase = norm(row.get("ngram"))
            if phrase:
                result[phrase] = max(result.get(phrase, 0), int(row.get("count") or 0))
    return result


def flatten_dictionary(engine, rows, source):
    result = []
    for row in rows:
        for size in (1, 2, 3):
            phrase = row.get(f"ngram_{size}")
            if phrase:
                result.append({
                    "engine": engine,
                    "cluster": row.get("cluster", ""),
                    "source": source,
                    "phrase": phrase,
                    "n": size,
                    "top_frequency": int(row.get(f"freq_{size}") or 0),
                })
    return result


def combine(serp, page, serp_path="", page_path=""):
    if serp.get("schema_version") != 1 or not isinstance(serp.get("engines"), dict):
        raise ValueError("Expected pos_extended schema_version=1 with engines")
    if page.get("mode") != "ngrams" or not isinstance(page.get("report"), dict):
        raise ValueError("Expected text-analysis ngrams JSON")
    page_freq = page_frequency(page)
    snippets, titles, highlights, dictionary = [], [], [], []
    for engine, data in sorted(serp["engines"].items()):
        for row in data.get("snippets", []):
            snippets.append({"engine": engine, **row})
        for row in data.get("highlights", []):
            highlights.append({"engine": engine, **row})
        dictionary += flatten_dictionary(engine, data.get("ngrams", []), "snippet")
        title_rows = flatten_dictionary(engine, data.get("titles", []), "title")
        dictionary += title_rows
        titles += title_rows

    combined = defaultdict(lambda: {"top_frequency": 0, "engines": set(), "sources": set(), "clusters": set()})
    for row in dictionary:
        key = norm(row["phrase"])
        item = combined[key]
        item["top_frequency"] += row["top_frequency"]
        item["engines"].add(row["engine"])
        item["sources"].add(row["source"])
        item["clusters"].add(row["cluster"])
    comparison = []
    for phrase, item in combined.items():
        page_count = page_freq.get(phrase, 0)
        comparison.append({
            "phrase": phrase,
            "engines": ", ".join(sorted(item["engines"])),
            "sources": ", ".join(sorted(item["sources"])),
            "clusters": " | ".join(sorted(item["clusters"])),
            "top_frequency": item["top_frequency"],
            "page_frequency": page_count,
            "status": "present" if page_count else "missing",
        })
    comparison.sort(key=lambda row: (row["status"] != "missing", -row["top_frequency"], row["phrase"]))
    return {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_kind": serp.get("dataset_kind"),
        "mode": "offline_saved_sources",
        "network_requests": 0,
        "target_domain": serp.get("target_domain"),
        "page_url": page.get("url"),
        "sources": {"serp_json": str(serp_path), "page_json": str(page_path)},
        "limitations": [
            "Fixture data is synthetic and is not a live ranking measurement." if serp.get("dataset_kind") == "test_fixture" else "SERP data comes from saved provider responses.",
            "Frequency is a count in the saved sample, not search demand or a required keyword density.",
            "Missing means absent from the saved page n-gram report, not a writing recommendation by itself.",
        ],
        "summary": {
            "engines": sorted(serp["engines"]),
            "snippets": len(snippets),
            "titles_terms": len(titles),
            "provider_highlights": len(highlights),
            "dictionary_rows": len(dictionary),
            "comparison_terms": len(comparison),
            "missing_terms": sum(row["status"] == "missing" for row in comparison),
        },
        "highlights": highlights,
        "titles": titles,
        "snippet_dictionary": [row for row in dictionary if row["source"] == "snippet"],
        "snippets": snippets,
        "page_comparison": comparison,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serp-json", type=Path, required=True)
    parser.add_argument("--page-json", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.output.exists():
            raise FileExistsError("Output already exists")
        result = combine(load_json(args.serp_json), load_json(args.page_json),
                         args.serp_json.resolve(), args.page_json.resolve())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        print(json.dumps({"saved": str(args.output), **result["summary"], "network_requests": 0}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
