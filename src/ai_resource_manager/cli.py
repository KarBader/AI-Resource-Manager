# SPDX-License-Identifier: GPL-3.0-only
"""Command-line presentation only."""
import argparse
import json
from pathlib import Path
import sys

from .catalog import browse
from .schema import KINDS, STATES


def main(launch_dir):
    parser = argparse.ArgumentParser(description="AI Resource Manager | Offline catalog browser")
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--catalog", type=Path, help="Read a single catalog")
    sources.add_argument("--catalog-dir", type=Path, help="Read JSON catalogs in one folder")
    parser.add_argument("--json", action="store_true", help="Emit items and warnings as JSON")
    parser.add_argument("--kind", choices=KINDS)
    parser.add_argument("--status", choices=STATES + ("unreviewed",))
    parser.add_argument("--search", help="Match key, name, family, tags or variant key")
    parser.add_argument("--strict", action="store_true", help="Return exit code 1 on warnings")
    args = parser.parse_args()
    result = browse(args.catalog or args.catalog_dir or launch_dir / "catalogs",
                    single=args.catalog is not None)
    def matches(item):
        labels = [item["key"], item["name"], item.get("family", ""), *item.get("tags", [])]
        labels.extend(v["key"] for v in item.get("variants", []))
        return ((not args.kind or item["kind"] == args.kind)
                and (not args.status or item["status"] == args.status)
                and (not args.search or any(args.search.casefold() in s.casefold() for s in labels)))

    result["items"] = [item for item in result["items"] if matches(item)]
    code = int(bool(args.strict and result["warnings"]))
    if args.json:
        print(json.dumps(result))
        return code
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    print("AI Resource Manager v7 | Offline catalog preview")
    for warning in result["warnings"]:
        print("Warning:", warning, file=sys.stderr)
    for item in result["items"]:
        print(item["kind"], item["status"], item["key"], item["name"], sep="  |  ")
        for variant in item.get("variants", []):
            print("    variant", variant["key"], variant.get("quantization", ""))
    print(f"Entries: {len(result['items'])}   Warnings: {len(result['warnings'])}")
    if not result["items"]:
        print("Choose a file with --catalog or a folder with --catalog-dir.")
    return code
