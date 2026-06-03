"""
Elastic What's New — SA Demo Tool
Queries release notes from Elasticsearch (fast) or falls back to live scraping.
"""

import streamlit as st
from collections import defaultdict
from scraper import (
    ELASTIC_VERSIONS,
    SOURCES,
    get_highlights,
    get_breaking_changes,
    versions_between,
    docs_url,
    kibana_url,
    observability_url,
    security_url,
    breaking_url,
)
from elastic_client import get_client, client_info
from indexer import (
    INDEX,
    ensure_index,
    check_for_new_notes,
    index_version,
    index_all,
    query_highlights,
    query_breaking,
    get_indexed_versions,
    missing_versions,
    doc_counts,
)

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Elastic What's New",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Styles ────────────────────────────────────────────────────────────────────
st.markdown(
    """
    <style>
    :root {
        --elastic-blue: #0077CC;
        --elastic-yellow: #FEC514;
        --elastic-orange: #FF7E00;
        --card-bg: #f5f7fa;
        --breaking-bg: #fff8f0;
    }

    .hero {
        background: linear-gradient(135deg, #0a0d14 0%, #1d3461 100%);
        padding: 2.2rem 2.5rem;
        border-radius: 12px;
        margin-bottom: 1.8rem;
        border-left: 6px solid var(--elastic-yellow);
    }
    .hero h1 { color: var(--elastic-yellow); margin: 0 0 0.3rem 0; font-size: 2rem; }
    .hero p  { color: #cdd6f4; margin: 0; font-size: 1rem; }

    .feat-card {
        background: var(--card-bg);
        border-left: 4px solid var(--elastic-blue);
        padding: 0.85rem 1rem;
        margin: 0.45rem 0;
        border-radius: 0 6px 6px 0;
        box-shadow: 0 1px 3px rgba(0,0,0,.06);
    }
    .feat-card strong { color: #111; font-size: 0.97rem; }
    .feat-card p { color: #444; font-size: 0.88rem; margin: 0.3rem 0 0 0; }

    .rn-card {
        background: #f0f3f8;
        border-left: 3px dashed #aac;
        padding: 0.6rem 1rem;
        margin: 0.3rem 0;
        border-radius: 0 6px 6px 0;
    }
    .rn-card strong { color: #333; font-size: 0.91rem; }
    .rn-label {
        display: inline-block;
        background: #dde3ee;
        color: #556;
        border-radius: 8px;
        padding: 0px 6px;
        font-size: 0.68rem;
        font-weight: 600;
        margin-left: 4px;
        vertical-align: middle;
    }

    .break-card {
        background: var(--breaking-bg);
        border-left: 4px solid var(--elastic-orange);
        padding: 0.85rem 1rem;
        margin: 0.45rem 0;
        border-radius: 0 6px 6px 0;
        box-shadow: 0 1px 3px rgba(0,0,0,.06);
    }
    .break-card .label { font-size: 0.75rem; font-weight: 700; text-transform: uppercase; }
    .break-card p { color: #333; font-size: 0.88rem; margin: 0.3rem 0 0 0; }

    .vbadge {
        display: inline-block;
        background: var(--elastic-blue);
        color: #fff;
        border-radius: 12px;
        padding: 1px 10px;
        font-size: 0.78rem;
        font-weight: 600;
        margin-right: 6px;
    }
    .cpill {
        display: inline-block;
        background: #e8f0fb;
        color: var(--elastic-blue);
        border-radius: 12px;
        padding: 1px 8px;
        font-size: 0.75rem;
        font-weight: 600;
        margin-left: 6px;
    }
    .es-badge {
        display: inline-block;
        border-radius: 6px;
        padding: 2px 8px;
        font-size: 0.72rem;
        font-weight: 700;
        color: #fff;
        margin-right: 4px;
    }
    .status-dot {
        display: inline-block;
        width: 8px; height: 8px;
        border-radius: 50%;
        margin-right: 6px;
    }

    [data-testid="stSidebar"] { background: #0a0d14; }
    [data-testid="stSidebar"] * { color: #cdd6f4 !important; }
    [data-testid="stMetricValue"] { font-size: 2rem !important; }

    .stButton > button {
        background: var(--elastic-blue) !important;
        color: #fff !important;
        border: none !important;
        border-radius: 6px !important;
        font-size: 1rem !important;
        padding: 0.5rem 1.5rem !important;
    }
    .stButton > button:hover { background: #005fa3 !important; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ── Elasticsearch connection (cached for the session) ─────────────────────────
@st.cache_resource(show_spinner=False)
def _es_client():
    return get_client()

es = _es_client()
es_connected = es is not None

# ── Hero ──────────────────────────────────────────────────────────────────────
st.markdown(
    """
    <div class="hero">
        <h1>⚡ Elastic What's New</h1>
        <p>Show customers what they gain — and what to watch out for — when upgrading the Elastic Stack.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    # ES connection status
    if es_connected:
        info = client_info(es)
        st.markdown(
            f'<span class="status-dot" style="background:#00BFB3;"></span>'
            f'**Elasticsearch connected**  \n'
            f'<small style="color:#aaa;">cluster: {info.get("cluster","?")} &nbsp;|&nbsp; '
            f'v{info.get("version","?")}</small>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            '<span class="status-dot" style="background:#FF7E00;"></span>'
            '**No ES connection** — using live scraping',
            unsafe_allow_html=True,
        )
        st.caption("Set ES_URL (and ES_API_KEY or ES_PASSWORD) in a `.env` file to enable fast ES-backed queries.")

    st.markdown("---")

    # ── Check for New Notes ───────────────────────────────────────────────────
    if es_connected:
        st.markdown("### 🔄 Release Notes Index")
        status = check_for_new_notes(es)
        n_missing = len(status["missing"])
        n_indexed = len(status["indexed"])
        latest = status["latest_indexed"]

        st.markdown(
            f"**{n_indexed}** versions indexed  \n"
            f"**{n_missing}** versions missing"
            + (f"  \nLatest: `{latest}`" if latest else "")
        )

        if n_missing:
            st.caption(f"Missing: {', '.join(status['missing'][:5])}" +
                       (f" +{n_missing-5} more" if n_missing > 5 else ""))

        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("Index missing", use_container_width=True,
                         help="Fetch and index versions not yet in Elasticsearch"):
                st.session_state["run_index_missing"] = True
        with col_b:
            if st.button("Index all", use_container_width=True,
                         help="Re-fetch and re-index every known version"):
                st.session_state["run_index_all"] = True

        st.markdown("---")

    # ── Display settings ──────────────────────────────────────────────────────
    st.markdown("### Settings")

    use_cache = st.toggle(
        "Use scraper cache",
        value=True,
        help="Only relevant when Elasticsearch is not connected, or when indexing.",
    )
    group_by = st.radio("Group results by", ["Version", "Category", "Source"], index=0)

    st.markdown("---")
    st.markdown("### Filter by product")
    selected_sources = st.multiselect(
        "Show features from", SOURCES, default=SOURCES,
    )
    show_release_notes = st.toggle(
        "Include release notes items", value=True,
        help="Items from 'New features'/'Features' sections of release notes (in addition to curated highlights).",
    )

    st.markdown("---")
    st.markdown("### About")
    mode_label = "Elasticsearch index" if es_connected else "live scraping"
    st.markdown(
        f"Data served from **{mode_label}**.  \n"
        "Sources: Elasticsearch, Kibana, Observability, Security — "
        "curated highlights + full release notes."
    )

# ── Indexing jobs (triggered from sidebar buttons) ────────────────────────────
if es_connected and st.session_state.get("run_index_missing"):
    st.session_state.pop("run_index_missing")
    status = check_for_new_notes(es)
    to_index = status["missing"]
    if not to_index:
        st.success("All versions already indexed.")
    else:
        st.info(f"Indexing {len(to_index)} missing version(s)…")
        prog = st.progress(0)
        log = st.empty()
        results = {}
        for i, ver in enumerate(to_index):
            log.text(f"Indexing {ver}…")
            results[ver] = index_version(es, ver, use_cache=use_cache, delete_first=True)
            prog.progress((i + 1) / len(to_index))
        prog.empty()
        log.empty()
        total = sum(r["total"] for r in results.values())
        st.success(f"Indexed {total} documents across {len(results)} version(s).")
        # Clear cached client so sidebar refreshes
        st.cache_resource.clear()
        st.rerun()

if es_connected and st.session_state.get("run_index_all"):
    st.session_state.pop("run_index_all")
    st.info(f"Re-indexing all {len(ELASTIC_VERSIONS)} versions — this may take a few minutes…")
    prog = st.progress(0)
    log = st.empty()
    results = {}
    for i, ver in enumerate(ELASTIC_VERSIONS):
        log.text(f"Re-indexing {ver}…")
        results[ver] = index_version(es, ver, use_cache=use_cache, delete_first=True)
        prog.progress((i + 1) / len(ELASTIC_VERSIONS))
    prog.empty()
    log.empty()
    total = sum(r["total"] for r in results.values())
    st.success(f"Re-indexed {total} documents across {len(results)} version(s).")
    st.cache_resource.clear()
    st.rerun()

# ── Source colour helpers ─────────────────────────────────────────────────────
SOURCE_COLORS = {
    "Elasticsearch": "#0077CC",
    "Kibana":        "#F04E98",
    "Observability": "#00BFB3",
    "Security":      "#FF7E00",
}

def source_badge(source: str) -> str:
    color = SOURCE_COLORS.get(source, "#888")
    return (
        f'<span class="es-badge" style="background:{color};">'
        f'{source}</span>'
    )

def _link_html(url: str) -> str:
    if not url:
        return ""
    return (
        f' <a href="{url}" target="_blank" rel="noopener noreferrer" '
        f'style="color:#0077CC;font-size:0.8rem;text-decoration:none;" '
        f'title="Open in docs">↗</a>'
    )

def feat_card(h: dict) -> str:
    src   = h.get("source", "Elasticsearch")
    sub   = h.get("subcategory", "")
    desc  = h.get("description", "")
    is_rn = h.get("from_release_notes", False)
    link  = _link_html(h.get("url", ""))

    sub_html = f'<span class="cpill">{sub}</span>' if sub else ""

    if is_rn:
        return (
            f'<div class="rn-card">'
            f'{source_badge(src)}'
            f'<span class="rn-label">Release Notes</span> '
            f'<strong>{h["title"]}</strong>{link}'
            f'<span class="cpill">{h["category"]}</span>'
            f'</div>'
        )
    return (
        f'<div class="feat-card">'
        f'{source_badge(src)}'
        f'<strong>{h["title"]}</strong>{link}'
        f'<span class="cpill">{h["category"]}</span>{sub_html}'
        f'{"<p>" + desc + "</p>" if desc else ""}'
        f'</div>'
    )

# ── Version selectors ─────────────────────────────────────────────────────────
col1, col2 = st.columns(2)

with col1:
    default_from = "8.10" if "8.10" in ELASTIC_VERSIONS else ELASTIC_VERSIONS[-4]
    from_ver = st.selectbox(
        "Current version (customer is on)",
        ELASTIC_VERSIONS,
        index=ELASTIC_VERSIONS.index(default_from),
    )

with col2:
    available_targets = [
        v for v in ELASTIC_VERSIONS
        if ELASTIC_VERSIONS.index(v) > ELASTIC_VERSIONS.index(from_ver)
    ]
    if not available_targets:
        st.warning("Already on the latest known version.")
        st.stop()
    to_ver = st.selectbox(
        "Target version (upgrading to)",
        available_targets,
        index=len(available_targets) - 1,
    )

go = st.button("Show What's New", use_container_width=False)

# ── Main results ──────────────────────────────────────────────────────────────
if go:
    versions = versions_between(from_ver, to_ver)
    if not versions:
        st.warning("Target must be newer than current version.")
        st.stop()

    # ── Data retrieval ────────────────────────────────────────────────────────
    if es_connected:
        # Check whether the requested versions are in the index
        indexed = set(get_indexed_versions(es).keys())
        not_indexed = [v for v in versions if v not in indexed]

        if not_indexed:
            st.warning(
                f"{len(not_indexed)} version(s) not yet in Elasticsearch "
                f"({', '.join(not_indexed)}). Fetching live and indexing now…"
            )
            prog = st.progress(0)
            for i, ver in enumerate(not_indexed):
                index_version(es, ver, use_cache=use_cache, delete_first=True)
                prog.progress((i + 1) / len(not_indexed))
            prog.empty()

        # Query from ES
        all_highlights = query_highlights(es, from_ver, to_ver, sources=selected_sources)
        all_breaking   = query_breaking(es, from_ver, to_ver)
        data_source_label = f"Elasticsearch index `{INDEX}`"

    else:
        # Live scraping fallback
        all_highlights, all_breaking = [], []
        prog = st.progress(0)
        status_ph = st.empty()
        for i, ver in enumerate(versions):
            status_ph.text(f"Scraping highlights for {ver}…")
            all_highlights.extend(get_highlights(ver, use_cache=use_cache))
            status_ph.text(f"Scraping breaking changes for {ver}…")
            all_breaking.extend(get_breaking_changes(ver, use_cache=use_cache))
            prog.progress((i + 1) / len(versions))
        prog.empty()
        status_ph.empty()
        data_source_label = "live scraping (elastic.co/guide)"

    # Apply filters
    all_highlights = [
        h for h in all_highlights
        if h.get("source", "Elasticsearch") in selected_sources
        and (show_release_notes or not h.get("from_release_notes", False))
    ]

    curated_count = sum(1 for h in all_highlights if not h.get("from_release_notes"))
    rn_count      = sum(1 for h in all_highlights if h.get("from_release_notes"))

    # ── Metrics ───────────────────────────────────────────────────────────────
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Versions",         len(versions))
    m2.metric("Highlights",       curated_count, help="From curated What's New pages")
    m3.metric("Release notes",    rn_count,      help="From New features / Features sections")
    m4.metric("Breaking changes", sum(1 for b in all_breaking if b.get("change_type") == "breaking"))
    m5.metric("Deprecations",     sum(1 for b in all_breaking if b.get("change_type") == "deprecation"))

    st.caption(f"Data from: {data_source_label}")
    st.markdown("---")

    # ── Tabs ──────────────────────────────────────────────────────────────────
    tab_new, tab_breaking, tab_links = st.tabs(
        ["✨ What's New", "⚠️ Breaking Changes & Deprecations", "🔗 Official Docs"]
    )

    # ── What's New ────────────────────────────────────────────────────────────
    with tab_new:
        if not all_highlights:
            st.info(
                "No highlights found for the selected sources and versions. "
                "Use the sidebar to index them, or check the **Official Docs** tab."
            )
        else:
            all_cats = sorted({h["category"] for h in all_highlights})
            selected_cats = st.multiselect(
                "Filter by category", all_cats, default=all_cats, key="cat_filter"
            )
            filtered = [h for h in all_highlights if h["category"] in selected_cats]

            if group_by == "Version":
                by_ver: dict[str, list] = defaultdict(list)
                for h in filtered:
                    by_ver[h["version"]].append(h)
                for ver in versions:
                    items = by_ver.get(ver, [])
                    if not items:
                        continue
                    curated = sum(1 for x in items if not x.get("from_release_notes"))
                    rn      = sum(1 for x in items if x.get("from_release_notes"))
                    label = f"Elastic Stack {ver}  —  {curated} highlights"
                    if rn:
                        label += f" + {rn} release note items"
                    with st.expander(label, expanded=True):
                        for h in items:
                            st.markdown(feat_card(h), unsafe_allow_html=True)

            elif group_by == "Category":
                by_cat: dict[str, list] = defaultdict(list)
                for h in filtered:
                    by_cat[h["category"]].append(h)
                for cat in sorted(by_cat):
                    items = by_cat[cat]
                    with st.expander(f"{cat}  ({len(items)} features)", expanded=True):
                        for h in items:
                            st.markdown(
                                f'<div class="feat-card">'
                                f'<span class="vbadge">{h["version"]}</span>'
                                f'{source_badge(h.get("source",""))}'
                                f'<strong>{h["title"]}</strong>{_link_html(h.get("url",""))}'
                                f'<p>{h.get("description","")}</p>'
                                f'</div>',
                                unsafe_allow_html=True,
                            )

            else:  # Source
                by_src: dict[str, list] = defaultdict(list)
                for h in filtered:
                    by_src[h.get("source", "Elasticsearch")].append(h)
                for src in SOURCES:
                    items = by_src.get(src, [])
                    if not items:
                        continue
                    color = SOURCE_COLORS.get(src, "#888")
                    with st.expander(f"{src}  ({len(items)} features)", expanded=True):
                        for h in items:
                            st.markdown(
                                f'<div class="feat-card" style="border-left-color:{color};">'
                                f'<span class="vbadge">{h["version"]}</span>'
                                f'<strong>{h["title"]}</strong>{_link_html(h.get("url",""))}'
                                f'<span class="cpill">{h["category"]}</span>'
                                f'<p>{h.get("description","")}</p>'
                                f'</div>',
                                unsafe_allow_html=True,
                            )

    # ── Breaking changes ──────────────────────────────────────────────────────
    with tab_breaking:
        breaking_items    = [b for b in all_breaking if b.get("change_type") == "breaking"]
        deprecation_items = [b for b in all_breaking if b.get("change_type") == "deprecation"]

        if not all_breaking:
            st.success("No breaking changes found for these versions.")
            st.caption("Always verify against the official docs linked in the **Official Docs** tab.")
        else:
            if breaking_items:
                st.subheader(f"Breaking Changes ({len(breaking_items)})")
                by_ver = defaultdict(list)
                for b in breaking_items:
                    by_ver[b["version"]].append(b)
                for ver in versions:
                    items = by_ver.get(ver, [])
                    if not items:
                        continue
                    with st.expander(f"v{ver}  ({len(items)} changes)", expanded=True):
                        for b in items:
                            st.markdown(
                                f'<div class="break-card">'
                                f'<span class="label" style="color:#c0392b;">Breaking</span>'
                                f'<span class="cpill">{b["category"]}</span>'
                                f'<p>{b["text"]}</p>'
                                f'</div>',
                                unsafe_allow_html=True,
                            )

            if deprecation_items:
                st.subheader(f"Deprecations ({len(deprecation_items)})")
                by_ver = defaultdict(list)
                for b in deprecation_items:
                    by_ver[b["version"]].append(b)
                for ver in versions:
                    items = by_ver.get(ver, [])
                    if not items:
                        continue
                    with st.expander(f"v{ver}  ({len(items)} deprecations)", expanded=True):
                        for b in items:
                            st.markdown(
                                f'<div class="break-card">'
                                f'<span class="label" style="color:#e67e22;">Deprecation</span>'
                                f'<span class="cpill">{b["category"]}</span>'
                                f'<p>{b["text"]}</p>'
                                f'</div>',
                                unsafe_allow_html=True,
                            )

    # ── Official Docs ─────────────────────────────────────────────────────────
    with tab_links:
        st.markdown("Direct links to official Elastic documentation for each version in the upgrade path.")
        for ver in versions:
            st.markdown(
                f"**{ver}**  \n"
                f"- [Elasticsearch Highlights]({docs_url(ver)})  \n"
                f"- [Kibana What's New]({kibana_url(ver)})  \n"
                f"- [Observability What's New]({observability_url(ver)})  \n"
                f"- [Security What's New]({security_url(ver)})  \n"
                f"- [Breaking Changes (ES Migration Guide)]({breaking_url(ver)})  \n"
                f"- [Elasticsearch Release Notes](https://www.elastic.co/guide/en/elasticsearch/reference/{ver}/release-notes.html)  \n"
                f"- [Kibana Release Notes](https://www.elastic.co/guide/en/kibana/{ver}/release-notes.html)"
            )
            st.markdown("---")

# ── Footer ────────────────────────────────────────────────────────────────────
st.markdown(
    "<div style='text-align:center;color:#888;font-size:0.8rem;margin-top:2rem;'>"
    "Built for Elastic Solutions Architects &nbsp;|&nbsp; "
    "Data sourced from <a href='https://www.elastic.co/guide' style='color:#0077CC;'>elastic.co/guide</a>"
    "</div>",
    unsafe_allow_html=True,
)
