"""
Pre-fetch and cache all Elastic Stack highlights and breaking changes pages.
Run this before an offline demo:  python prefetch.py
"""

import sys
from scraper import ELASTIC_VERSIONS, get_highlights, get_breaking_changes

def main():
    versions = ELASTIC_VERSIONS
    if len(sys.argv) == 3:
        # Allow: python prefetch.py 8.10 9.0
        from_ver, to_ver = sys.argv[1], sys.argv[2]
        from scraper import versions_between
        versions = versions_between(from_ver, to_ver)
        if not versions:
            print(f"No versions found between {from_ver} and {to_ver}")
            return

    total = len(versions)
    print(f"Pre-fetching {total} versions...\n")

    for i, ver in enumerate(versions, 1):
        print(f"[{i:>2}/{total}] {ver} — highlights ", end="", flush=True)
        h = get_highlights(ver)
        print(f"({len(h)} found)  breaking changes ", end="", flush=True)
        b = get_breaking_changes(ver)
        print(f"({len(b)} found)")

    print("\nDone. All data cached in .cache/")

if __name__ == "__main__":
    main()
