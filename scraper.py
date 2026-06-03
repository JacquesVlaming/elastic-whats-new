"""
Scraper for Elastic Stack release highlights and breaking changes.
Fetches from elastic.co/guide and caches responses locally.

Sources per version:
  - Elasticsearch release highlights  (release-highlights.html)
  - Kibana what's new                 (kibana/{v}/whats-new.html)
  - Observability what's new          (observability/{v}/whats-new.html)
  - Security what's new               (security/{v}/whats-new.html)
  - Elasticsearch release notes       (release-notes-{v}.0.html  → "New features")
  - Kibana release notes              (kibana/{v}/release-notes-{v}.0.html → "Features")
  - Security release notes            (security/{v}/release-notes-header-{v}.0.html → "New features")
  - Elasticsearch migration guide     (migrating-{v}.html → breaking changes / deprecations)
"""

import hashlib
import re
import requests
from pathlib import Path
from bs4 import BeautifulSoup

CACHE_DIR = Path(".cache")
CACHE_DIR.mkdir(exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
}

# All known Elastic Stack minor versions (7.x through 9.x)
ELASTIC_VERSIONS = [
    "7.0", "7.1", "7.2", "7.3", "7.4", "7.5", "7.6", "7.7", "7.8", "7.9",
    "7.10", "7.11", "7.12", "7.13", "7.14", "7.15", "7.16", "7.17",
    "8.0", "8.1", "8.2", "8.3", "8.4", "8.5", "8.6", "8.7", "8.8", "8.9",
    "8.10", "8.11", "8.12", "8.13", "8.14", "8.15", "8.16", "8.17",
    "9.0", "9.1", "9.2", "9.3",
]

# Source labels used as display names and filter options
SOURCES = ["Elasticsearch", "Kibana", "Observability", "Security"]

# Category keywords for auto-tagging (evaluated in order; first match wins)
CATEGORY_KEYWORDS = {
    "Security": [
        "security", "siem", "edr", "threat", "detection", "alert", "tls", "auth",
        "rbac", "privilege", "entity risk", "entity analytic", "ai assistant",
        "automatic import", "case template", "rule", "endpoint", "defend",
    ],
    "Observability": [
        "observability", "apm", "tracing", "metric", "log", "monitor", "uptime",
        "synthetics", "profil", "slo", "otel", "opentelemetry", "infrastructure",
        "logsdb", "host", "universal profiling", "service", "data set quality",
    ],
    "Search": [
        "search", "vector", "knn", "semantic", "retrieval", "hybrid", "bm25",
        "relevance", "rank", "esql", "es|ql", "query rules", "elser",
    ],
    "Machine Learning": [
        "machine learning", " ml ", "anomaly", "forecast", "nlp", "inference",
        "transform", "trained model", "generative ai", "llm", "gemini", "openai",
    ],
    "Kibana": [
        "kibana", "dashboard", "visualization", "lens", "canvas", "map",
        "discover", "alerting", "connector", "case", "reporting",
    ],
    "Elasticsearch": [
        "index", "shard", "mapping", "aggregat", "pipeline", "ingest",
        "snapshot", "rollup", "compression", "lucene",
    ],
    "Fleet & Agent": [
        "fleet", "elastic agent", "integration", "beats", "logstash", "otel collector",
    ],
}

# ── Utility ───────────────────────────────────────────────────────────────────

def _cache_key(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()


def fetch_html(url: str, use_cache: bool = True) -> str | None:
    cache_file = CACHE_DIR / f"{_cache_key(url)}.html"
    if use_cache and cache_file.exists():
        return cache_file.read_text(encoding="utf-8")
    try:
        resp = requests.get(url, timeout=15, headers=HEADERS)
        if resp.status_code == 200:
            cache_file.write_text(resp.text, encoding="utf-8")
            return resp.text
    except Exception:
        pass
    return None


def categorize(text: str) -> str:
    lower = text.lower()
    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(kw in lower for kw in keywords):
            return category
    return "General"


_SKIP_TITLES = {
    "contents", "on this page", "table of contents",
    "overview", "back to top", "highlights", "edit",
    "features and enhancements", "enhancements", "fixes", "bug fixes",
    "known issues", "deprecations", "breaking changes", "new features",
    "features",
}

def _is_boilerplate(title: str) -> bool:
    lower = title.lower()
    return (
        len(title) < 5
        or lower in _SKIP_TITLES
        or re.match(r"what.?s new in \d+\.\d+", lower) is not None
        or re.match(r"previous versions?:", lower) is not None
        or re.match(r"^\d+\.\d+\.\d+$", title) is not None
    )


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# ── Highlights parsers ────────────────────────────────────────────────────────

def _parse_h3_features(content, version: str, source: str) -> list[dict]:
    """
    Parse pages where h3 = feature title, optional paragraphs = description.
    Used for: Elasticsearch highlights, Observability, Security.
    """
    items = []
    seen = set()

    for header in content.find_all(["h2", "h3"]):
        title = _clean(header.get_text(" ", strip=True))
        if _is_boilerplate(title) or title in seen:
            continue
        seen.add(title)

        desc_parts = []
        for sib in header.find_next_siblings():
            if sib.name in ("h2", "h3"):
                break
            if sib.name == "p":
                t = _clean(sib.get_text(" ", strip=True))
                if t:
                    desc_parts.append(t)
            if len(desc_parts) >= 2:
                break

        description = " ".join(desc_parts)[:600]
        items.append({
            "title": title,
            "description": description,
            "version": version,
            "source": source,
            "category": categorize(f"{source} {title} {description}"),
        })

    return items


def _parse_h4_features(content, version: str, source: str) -> list[dict]:
    """
    Parse pages where h3 = area/subcategory and h4 = feature title.
    Used for: Kibana what's new.
    """
    items = []
    seen = set()
    current_area = ""

    for elem in content.find_all(["h2", "h3", "h4"]):
        level = elem.name
        title = _clean(elem.get_text(" ", strip=True))

        if level in ("h2", "h3"):
            if not _is_boilerplate(title):
                current_area = title
            continue

        # h4 = feature
        if _is_boilerplate(title) or title in seen:
            continue
        seen.add(title)

        desc_parts = []
        for sib in elem.find_next_siblings():
            if sib.name in ("h3", "h4"):
                break
            if sib.name == "p":
                t = _clean(sib.get_text(" ", strip=True))
                if t:
                    desc_parts.append(t)
            if len(desc_parts) >= 2:
                break

        description = " ".join(desc_parts)[:600]
        items.append({
            "title": title,
            "description": description,
            "version": version,
            "source": source,
            "subcategory": current_area,
            "category": categorize(f"{source} {current_area} {title} {description}"),
        })

    return items


def _parse_section_divs(content, version: str, source: str) -> list[dict]:
    """
    Parse pages using .section div structure (older Elastic docs pattern).
    """
    items = []
    seen = set()

    for section in content.find_all("div", class_="section"):
        header = section.find(["h2", "h3", "h4"])
        if not header:
            continue
        title = _clean(header.get_text(" ", strip=True))
        if _is_boilerplate(title) or title in seen:
            continue
        seen.add(title)

        paras = section.find_all("p")
        description = " ".join(_clean(p.get_text(" ", strip=True)) for p in paras[:2])[:600]
        items.append({
            "title": title,
            "description": description,
            "version": version,
            "source": source,
            "category": categorize(f"{source} {title} {description}"),
        })

    return items


def parse_product_highlights(html: str, version: str, source: str) -> list[dict]:
    """
    Universal highlights parser. Auto-detects page structure.
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["nav", "header", "footer", "script", "style"]):
        tag.decompose()

    content = (
        soup.find("div", id="content")
        or soup.find("main")
        or soup.find("article")
        or soup.body
    )
    if not content:
        return []

    # Check for .section divs (older format)
    sections = content.find_all("div", class_="section")
    if sections:
        items = _parse_section_divs(content, version, source)
        if items:
            return items

    # Check for h4 features (Kibana-style: h3=area, h4=feature)
    h4_count = len(content.find_all("h4"))
    h3_count = len(content.find_all("h3"))
    if h4_count > 3 and h4_count >= h3_count:
        items = _parse_h4_features(content, version, source)
        if items:
            return items

    # Default: h3 = feature (Observability, Security, ES)
    return _parse_h3_features(content, version, source)


# ── Release notes helpers ─────────────────────────────────────────────────────

# PR / issue reference patterns to strip from release-note items
_PR_RE = re.compile(
    r"\(\s*#\d+[\s,#\d]*\)"   # ( #12345 ) or ( #12345, #67890 )
    r"|#\d+"                   # bare #12345
    r"|\(\s*issue[s]?:.*?\)"   # (issue: #99064)
    r"|,\s*\[\s*#\d+\s*\][^)]*"  # , [#id](url) style
    , re.IGNORECASE
)

def _strip_pr_refs(text: str) -> str:
    """Remove GitHub PR/issue references and tidy up punctuation."""
    text = _PR_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text)
    text = text.strip(" .,;")
    return text


def parse_release_notes_features(
    html: str,
    version: str,
    source: str,
    *,
    section_names: tuple[str, ...] = ("New features", "Features"),
    stop_at_version_header: bool = False,
) -> list[dict]:
    """
    Parse "New features" / "Features" sections from a per-patch release notes page.

    Structure (ES and Kibana):
      h2 or h3: Version heading  (e.g. "Elasticsearch version 8.15.0")
        h3 or h4: Section name   (e.g. "New features", "Enhancements", "Bug fixes")
          [h4]: Optional sub-area label
          li: Individual feature items

    Security uses a slightly different structure:
      h3: Version (e.g. "8.15.0")
        h4: "New features" / "Enhancements" / "Bug fixes"
          li: items

    Args:
        stop_at_version_header: if True, stop collecting once the version heading
            changes (useful for multi-version pages like Security).
    """
    soup = BeautifulSoup(html, "html.parser")
    items = []

    for tag in soup.find_all(["nav", "header", "footer", "script", "style"]):
        tag.decompose()

    content = soup.find("div", id="content") or soup.find("main") or soup.body
    if not content:
        return items

    in_target_section = False
    found_version_heading = False

    for elem in content.find_all(["h2", "h3", "h4", "li"]):
        tag_text = _clean(elem.get_text(" ", strip=True))
        tag_lower = tag_text.lower()

        # Version headings — detect the .0 release section
        if elem.name in ("h2", "h3"):
            is_version_heading = (
                re.search(r"\d+\.\d+\.0\b", tag_text) is not None
                or re.search(r"version\s+\d+\.\d+\.0\b", tag_lower) is not None
            )
            if is_version_heading:
                if found_version_heading and stop_at_version_header:
                    # We've moved past the .0 block in a multi-version page
                    break
                found_version_heading = True

            # Check if this is a target section heading
            in_target_section = tag_text in section_names
            continue

        # h4 acts as section name in Security release notes
        if elem.name == "h4":
            in_target_section = tag_text in section_names
            continue

        # li items
        if elem.name == "li" and in_target_section:
            # Skip items nested inside other lists (already processed by parent li)
            if elem.parent and elem.parent.name == "li":
                continue
            raw = _clean(elem.get_text(" ", strip=True))
            cleaned = _strip_pr_refs(raw)
            if len(cleaned) < 15:
                continue
            # Skip items that are obviously just navigation links
            if re.match(r"^\d+\.\d+\.\d+$", cleaned):
                continue
            items.append({
                "title": cleaned[:200],
                "description": "",
                "version": version,
                "source": source,
                "category": categorize(f"{source} {cleaned}"),
                "from_release_notes": True,
            })

    return items


def get_es_release_notes_features(version: str, use_cache: bool = True) -> list[dict]:
    """Fetch 'New features' from the Elasticsearch {version}.0 release notes."""
    url = (
        f"https://www.elastic.co/guide/en/elasticsearch/reference"
        f"/{version}/release-notes-{version}.0.html"
    )
    html = fetch_html(url, use_cache=use_cache)
    if not html:
        return []
    items = parse_release_notes_features(html, version, "Elasticsearch",
                                         section_names=("New features",))
    for item in items:
        item.setdefault("url", url)
    return items


def get_kibana_release_notes_features(version: str, use_cache: bool = True) -> list[dict]:
    """Fetch 'Features' from the Kibana {version}.0 release notes."""
    url = (
        f"https://www.elastic.co/guide/en/kibana"
        f"/{version}/release-notes-{version}.0.html"
    )
    html = fetch_html(url, use_cache=use_cache)
    if not html:
        return []
    items = parse_release_notes_features(html, version, "Kibana",
                                         section_names=("Features",))
    for item in items:
        item.setdefault("url", url)
    return items


def get_security_release_notes_features(version: str, use_cache: bool = True) -> list[dict]:
    """Fetch 'New features' from the Security {version}.0 release notes."""
    url = (
        f"https://www.elastic.co/guide/en/security"
        f"/{version}/release-notes-header-{version}.0.html"
    )
    html = fetch_html(url, use_cache=use_cache)
    if not html:
        return []
    items = parse_release_notes_features(
        html, version, "Security",
        section_names=("New features", "Features"),
        stop_at_version_header=True,
    )
    for item in items:
        item.setdefault("url", url)
    return items


# ── Per-product fetch functions ───────────────────────────────────────────────

def _fetch_highlights(urls: list[str], version: str, source: str,
                      use_cache: bool = True) -> list[dict]:
    for url in urls:
        html = fetch_html(url, use_cache=use_cache)
        if html:
            items = parse_product_highlights(html, version, source)
            if items:
                for item in items:
                    item.setdefault("url", url)
                return items
    return []


def get_es_highlights(version: str, use_cache: bool = True) -> list[dict]:
    return _fetch_highlights([
        f"https://www.elastic.co/guide/en/elasticsearch/reference/{version}/release-highlights.html",
        f"https://www.elastic.co/guide/en/elastic-stack/{version}/elastic-stack-highlights.html",
    ], version, "Elasticsearch", use_cache)


def get_kibana_highlights(version: str, use_cache: bool = True) -> list[dict]:
    return _fetch_highlights([
        f"https://www.elastic.co/guide/en/kibana/{version}/whats-new.html",
    ], version, "Kibana", use_cache)


def get_observability_highlights(version: str, use_cache: bool = True) -> list[dict]:
    return _fetch_highlights([
        f"https://www.elastic.co/guide/en/observability/{version}/whats-new.html",
    ], version, "Observability", use_cache)


def get_security_highlights(version: str, use_cache: bool = True) -> list[dict]:
    return _fetch_highlights([
        f"https://www.elastic.co/guide/en/security/{version}/whats-new.html",
    ], version, "Security", use_cache)


def get_highlights(version: str, use_cache: bool = True) -> list[dict]:
    """
    Fetch highlights from all product sources for the given version.
    Priority order: curated highlights first, then release-note items.
    Returns a combined deduplicated list.
    """
    all_items: list[dict] = []
    seen_titles: set[str] = set()

    def _add(items: list[dict]) -> None:
        for item in items:
            key = item["title"].lower()
            if key not in seen_titles:
                seen_titles.add(key)
                all_items.append(item)

    # 1. Curated "What's New" / highlights pages (highest quality)
    _add(get_es_highlights(version, use_cache))
    _add(get_kibana_highlights(version, use_cache))
    _add(get_observability_highlights(version, use_cache))
    _add(get_security_highlights(version, use_cache))

    # 2. Release notes "New features" / "Features" sections (broader coverage)
    _add(get_es_release_notes_features(version, use_cache))
    _add(get_kibana_release_notes_features(version, use_cache))
    _add(get_security_release_notes_features(version, use_cache))

    return all_items


# ── Breaking changes ──────────────────────────────────────────────────────────

def _clean_detail_text(tag) -> str:
    for span in tag.find_all(["strong", "span"]):
        if span.get_text(strip=True) in ("Details", "Impact"):
            span.decompose()
    return _clean(tag.get_text(" ", strip=True))


def parse_breaking_changes_page(html: str, version: str) -> list[dict]:
    """
    Parse breaking changes from the Elasticsearch migration page (8.x/9.x).

    Structure:
      h3: Breaking changes
        h4: <Category label>
          <details>
            <summary>Change title</summary>
            <div><p>Details...</p><p>Impact...</p></div>
          </details>
      h3: Deprecations  (same)

    Falls back to <li> parsing for older (7.x) pages.
    """
    soup = BeautifulSoup(html, "html.parser")
    items = []

    for tag in soup.find_all(["nav", "header", "footer", "script", "style"]):
        tag.decompose()

    content = soup.find("div", id="content") or soup.find("main") or soup.body
    if not content:
        return items

    current_type: str | None = None
    current_category_label = "General"

    for elem in content.descendants:
        if not hasattr(elem, "name") or elem.name is None:
            continue

        if elem.name in ("h2", "h3"):
            txt = elem.get_text(strip=True).lower()
            if "breaking" in txt:
                current_type = "breaking"
            elif "deprecat" in txt:
                current_type = "deprecation"
            else:
                current_type = None
            continue

        if elem.name == "h4":
            current_category_label = elem.get_text(" ", strip=True)
            continue

        if current_type is None:
            continue

        # Modern format: <details> with <summary> title + inner div
        if elem.name == "details":
            summary = elem.find("summary")
            title = _clean(summary.get_text(" ", strip=True)) if summary else ""
            inner_div = elem.find("div")
            detail_text = _clean_detail_text(inner_div) if inner_div else ""

            if not title:
                continue

            text = f"{title}. {detail_text}".strip(" .")
            items.append({
                "text": text[:500],
                "type": current_type,
                "version": version,
                "category": categorize(f"{current_category_label} {text}"),
            })
            continue

        # Legacy format (7.x): list items
        if elem.name == "li" and elem.parent and elem.parent.name in ("ul", "ol"):
            clean = _clean(elem.get_text(" ", strip=True))
            if len(clean) > 15:
                items.append({
                    "text": clean[:400],
                    "type": current_type,
                    "version": version,
                    "category": categorize(f"{current_category_label} {clean}"),
                })

    return items


def get_breaking_changes(version: str, use_cache: bool = True) -> list[dict]:
    urls = [
        f"https://www.elastic.co/guide/en/elasticsearch/reference/{version}/migrating-{version}.html",
        f"https://www.elastic.co/guide/en/elasticsearch/reference/{version}/breaking-changes.html",
    ]
    for url in urls:
        html = fetch_html(url, use_cache=use_cache)
        if html:
            parsed = parse_breaking_changes_page(html, version)
            if parsed:
                return parsed
    return []


# ── Version utilities ─────────────────────────────────────────────────────────

def versions_between(from_ver: str, to_ver: str) -> list[str]:
    try:
        fi = ELASTIC_VERSIONS.index(from_ver)
        ti = ELASTIC_VERSIONS.index(to_ver)
        if fi >= ti:
            return []
        return ELASTIC_VERSIONS[fi + 1 : ti + 1]
    except ValueError:
        return []


# ── Doc link helpers ──────────────────────────────────────────────────────────

def docs_url(version: str) -> str:
    return f"https://www.elastic.co/guide/en/elasticsearch/reference/{version}/release-highlights.html"

def kibana_url(version: str) -> str:
    return f"https://www.elastic.co/guide/en/kibana/{version}/whats-new.html"

def observability_url(version: str) -> str:
    return f"https://www.elastic.co/guide/en/observability/{version}/whats-new.html"

def security_url(version: str) -> str:
    return f"https://www.elastic.co/guide/en/security/{version}/whats-new.html"

def breaking_url(version: str) -> str:
    return f"https://www.elastic.co/guide/en/elasticsearch/reference/{version}/migrating-{version}.html"
