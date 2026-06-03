"""
Indexer — stores release notes data in Elasticsearch.

Index layout
------------
Index name : elastic-whats-new
Two document types (distinguished by the `doc_type` field):

  highlight
    version, version_sort, source, category, subcategory,
    title, description, from_release_notes, indexed_at

  breaking_change
    version, version_sort, category, change_type (breaking|deprecation),
    text, indexed_at

Document IDs are deterministic (content-hash) so re-indexing a version is
idempotent — existing docs are overwritten, removed docs stay until an
explicit delete-by-version is issued.
"""

import hashlib
from datetime import datetime, timezone

from elasticsearch import Elasticsearch
from elasticsearch.helpers import bulk

from scraper import (
    ELASTIC_VERSIONS,
    get_highlights,
    get_breaking_changes,
)

INDEX = "elastic-whats-new"

# ── Index mappings ────────────────────────────────────────────────────────────

MAPPINGS = {
    "settings": {
        "number_of_shards": 1,
        "number_of_replicas": 0,
    },
    "mappings": {
        "properties": {
            "doc_type":          {"type": "keyword"},
            "version":           {"type": "keyword"},
            "version_sort":      {"type": "integer"},   # major*1000+minor for range queries
            "source":            {"type": "keyword"},
            "category":          {"type": "keyword"},
            "subcategory":       {"type": "keyword"},
            "title":             {
                "type": "text",
                "fields": {"keyword": {"type": "keyword", "ignore_above": 512}},
            },
            "description":       {"type": "text"},
            "from_release_notes":{"type": "boolean"},
            # breaking changes
            "change_type":       {"type": "keyword"},
            "text":              {"type": "text"},
            # metadata
            "indexed_at":        {"type": "date"},
            "source_url":        {"type": "keyword", "index": False},
        }
    },
}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _version_sort(version: str) -> int:
    major, minor = version.split(".")
    return int(major) * 1000 + int(minor)


def _doc_id(*parts: str) -> str:
    raw = "|".join(parts)
    return hashlib.sha1(raw.encode()).hexdigest()[:20]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Index management ──────────────────────────────────────────────────────────

def ensure_index(client: Elasticsearch) -> None:
    if not client.indices.exists(index=INDEX):
        client.indices.create(index=INDEX, body=MAPPINGS)


def delete_version(client: Elasticsearch, version: str) -> int:
    """Delete all documents for a specific version. Returns deleted count."""
    resp = client.delete_by_query(
        index=INDEX,
        body={"query": {"term": {"version": version}}},
        refresh=True,
    )
    return resp.get("deleted", 0)


# ── Version status ────────────────────────────────────────────────────────────

def get_indexed_versions(client: Elasticsearch) -> dict[str, str]:
    """
    Return {version: last_indexed_at} for all versions stored in the index.
    Returns empty dict if index does not exist.
    """
    if not client.indices.exists(index=INDEX):
        return {}
    resp = client.search(
        index=INDEX,
        body={
            "size": 0,
            "aggs": {
                "versions": {
                    "terms": {"field": "version", "size": 500},
                    "aggs": {
                        "last_indexed": {"max": {"field": "indexed_at"}}
                    },
                }
            },
        },
    )
    return {
        b["key"]: b["last_indexed"]["value_as_string"] or ""
        for b in resp["aggregations"]["versions"]["buckets"]
    }


def missing_versions(client: Elasticsearch) -> list[str]:
    """Versions in ELASTIC_VERSIONS not yet indexed."""
    indexed = set(get_indexed_versions(client).keys())
    return [v for v in ELASTIC_VERSIONS if v not in indexed]


def doc_counts(client: Elasticsearch, version: str) -> dict[str, int]:
    """Return highlight / breaking_change counts for one version."""
    if not client.indices.exists(index=INDEX):
        return {}
    resp = client.search(
        index=INDEX,
        body={
            "size": 0,
            "query": {"term": {"version": version}},
            "aggs": {"by_type": {"terms": {"field": "doc_type", "size": 10}}},
        },
    )
    return {b["key"]: b["doc_count"] for b in resp["aggregations"]["by_type"]["buckets"]}


# ── Indexing ──────────────────────────────────────────────────────────────────

def _highlight_docs(version: str, use_cache: bool) -> list[dict]:
    now = _now()
    docs = []
    for h in get_highlights(version, use_cache=use_cache):
        docs.append({
            "_index": INDEX,
            "_id": _doc_id("h", version, h.get("source", ""), h["title"]),
            "_source": {
                "doc_type":           "highlight",
                "version":            version,
                "version_sort":       _version_sort(version),
                "source":             h.get("source", "Elasticsearch"),
                "category":           h.get("category", "General"),
                "subcategory":        h.get("subcategory", ""),
                "title":              h["title"],
                "description":        h.get("description", ""),
                "from_release_notes": h.get("from_release_notes", False),
                "indexed_at":         now,
            },
        })
    return docs


def _breaking_docs(version: str, use_cache: bool) -> list[dict]:
    now = _now()
    docs = []
    for b in get_breaking_changes(version, use_cache=use_cache):
        docs.append({
            "_index": INDEX,
            "_id": _doc_id("b", version, b["text"][:80]),
            "_source": {
                "doc_type":     "breaking_change",
                "version":      version,
                "version_sort": _version_sort(version),
                "category":     b.get("category", "General"),
                "change_type":  b.get("type", "breaking"),
                "text":         b["text"],
                "indexed_at":   now,
            },
        })
    return docs


def index_version(
    client: Elasticsearch,
    version: str,
    *,
    use_cache: bool = True,
    delete_first: bool = False,
) -> dict[str, int]:
    """
    Index (or re-index) all data for one version.

    Args:
        use_cache:    Pass cached HTML to the scraper (faster).
        delete_first: Delete existing docs for this version before indexing
                      (ensures stale entries are removed).

    Returns:
        {"highlights": N, "breaking": M, "total": N+M}
    """
    ensure_index(client)

    if delete_first:
        delete_version(client, version)

    docs = _highlight_docs(version, use_cache) + _breaking_docs(version, use_cache)

    if docs:
        ok, errors = bulk(client, docs, raise_on_error=False, refresh=True)
        if errors:
            # Non-fatal; log but continue
            print(f"[indexer] {len(errors)} errors indexing {version}: {errors[:2]}")

    h_count = sum(1 for d in docs if d["_source"]["doc_type"] == "highlight")
    b_count = sum(1 for d in docs if d["_source"]["doc_type"] == "breaking_change")
    return {"highlights": h_count, "breaking": b_count, "total": len(docs)}


def index_all(
    client: Elasticsearch,
    versions: list[str] | None = None,
    *,
    skip_indexed: bool = True,
    use_cache: bool = True,
    progress_callback=None,
) -> dict[str, dict]:
    """
    Index a list of versions (defaults to ELASTIC_VERSIONS).

    Args:
        skip_indexed:      Skip versions already in the index.
        progress_callback: Optional callable(version, i, total) for UI progress.

    Returns:
        {version: {"highlights": N, "breaking": M, "total": N+M}}
    """
    ensure_index(client)
    if versions is None:
        versions = ELASTIC_VERSIONS

    if skip_indexed:
        already = set(get_indexed_versions(client).keys())
        versions = [v for v in versions if v not in already]

    results = {}
    for i, version in enumerate(versions):
        if progress_callback:
            progress_callback(version, i, len(versions))
        results[version] = index_version(client, version, use_cache=use_cache,
                                         delete_first=True)

    return results


# ── Query helpers ─────────────────────────────────────────────────────────────

def _version_range_filter(from_ver: str, to_ver: str) -> dict:
    return {
        "range": {
            "version_sort": {
                "gt":  _version_sort(from_ver),
                "lte": _version_sort(to_ver),
            }
        }
    }


def query_highlights(
    client: Elasticsearch,
    from_ver: str,
    to_ver: str,
    sources: list[str] | None = None,
) -> list[dict]:
    """Return highlight documents for the version range, sorted by version asc."""
    must = [
        {"term": {"doc_type": "highlight"}},
        _version_range_filter(from_ver, to_ver),
    ]
    if sources:
        must.append({"terms": {"source": sources}})

    resp = client.search(
        index=INDEX,
        body={
            "size": 10_000,
            "query": {"bool": {"must": must}},
            "sort": [{"version_sort": "asc"}, {"_score": "desc"}],
        },
    )
    return [h["_source"] for h in resp["hits"]["hits"]]


def query_breaking(
    client: Elasticsearch,
    from_ver: str,
    to_ver: str,
) -> list[dict]:
    """Return breaking-change documents for the version range."""
    resp = client.search(
        index=INDEX,
        body={
            "size": 10_000,
            "query": {
                "bool": {
                    "must": [
                        {"term": {"doc_type": "breaking_change"}},
                        _version_range_filter(from_ver, to_ver),
                    ]
                }
            },
            "sort": [{"version_sort": "asc"}],
        },
    )
    return [h["_source"] for h in resp["hits"]["hits"]]


def check_for_new_notes(client: Elasticsearch) -> dict:
    """
    Compare indexed versions against the full ELASTIC_VERSIONS list.

    Returns:
        {
          "missing":  [versions not indexed at all],
          "indexed":  {version: last_indexed_at},
          "latest_indexed": version string or None,
        }
    """
    indexed = get_indexed_versions(client)
    missing = [v for v in ELASTIC_VERSIONS if v not in indexed]
    latest = max(indexed.keys(), key=_version_sort) if indexed else None
    return {
        "missing":        missing,
        "indexed":        indexed,
        "latest_indexed": latest,
    }
