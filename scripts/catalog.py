#!/usr/bin/env python3
"""Build or search catalog.json from the README; never reads Discord data."""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENTRY = re.compile(r"^- \[([^\]]+)\]\((https?://[^)]+)\)(.*)$")


def parse_catalog(readme):
    section = None
    projects = []
    seen = set()
    for line in readme.splitlines():
        if line.startswith("## "):
            section = line[3:]
        match = ENTRY.match(line)
        if not match or section in (None, "Contents", "Contributing"):
            continue
        name, url, suffix = match.groups()
        if " - " not in suffix:
            raise ValueError(f"Missing description: {name}")
        description = suffix.split(" - ", 1)[1]
        description = re.sub(r" \(\[demo\]\([^\n]+\)\)$", "", description)
        key = url.rstrip("/").lower()
        if key in seen:
            raise ValueError(f"Duplicate project URL: {url}")
        seen.add(key)
        projects.append({"name": name, "url": url, "category": section,
                         "description": description})
    return {"schema_version": 1, "projects": projects}


def render(catalog):
    return json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the generated catalog is stale")
    parser.add_argument("--search", help="Search names, descriptions, categories, and URLs")
    args = parser.parse_args()
    try:
        catalog = parse_catalog((ROOT / "README.md").read_text(encoding="utf-8"))
        if args.search is not None:
            query = args.search.casefold()
            matches = [p for p in catalog["projects"]
                       if query in " ".join(p.values()).casefold()]
            for p in matches:
                print(f"{p['name']} [{p['category']}]\n  {p['url']}\n  {p['description']}")
            return
        output = render(catalog)
        target = ROOT / "catalog.json"
        if args.check:
            if not target.exists() or target.read_text(encoding="utf-8") != output:
                parser.exit(1, "catalog.json is stale; run python3 scripts/catalog.py\n")
        else:
            target.write_text(output, encoding="utf-8")
            print(f"Indexed {len(catalog['projects'])} entries in {target.name}")
    except ValueError as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
