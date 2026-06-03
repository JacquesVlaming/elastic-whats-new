# Elastic What's New — SA Demo Tool

A Streamlit app for Elastic Solutions Architects to show customers exactly what they gain — and what to watch out for — when upgrading the Elastic Stack.

## Features

- Select any **from version** and **to version** across 7.x, 8.x, and 9.x
- Fetches **new features / highlights** from `elastic.co/guide` for each intermediate version
- Fetches **breaking changes** and **deprecations** from Elasticsearch release notes
- **Category tagging** (Security, Observability, Search, ML, Kibana, Fleet, etc.)
- **Group by version or category** for different conversation flows
- Local **caching** — fast after first load, works offline once cached
- Direct links to official docs for every version in the upgrade path

## Quick start

```bash
# 1. Clone / enter the project
cd elastic_whats_new

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the app
streamlit run app.py
```

The app opens at `http://localhost:8501`.

## Pre-cache for offline demos

Run this once before a customer meeting to cache all version data locally:

```bash
python prefetch.py
```

## Project structure

```
elastic_whats_new/
├── app.py           # Streamlit UI
├── scraper.py       # Web scraping & parsing logic
├── prefetch.py      # Optional: pre-download all versions
├── requirements.txt
└── .cache/          # Auto-created; cached HTML responses
```

## Tips for customer demos

- Use **"Group by Category"** in the sidebar to drive a conversation around a specific use case (e.g. Security or Observability).
- The **Breaking Changes** tab is great for proactively addressing upgrade concerns.
- The **Official Docs** tab provides direct links you can share with the customer.
- Toggle off **"Use cached data"** if you want to show the very latest content.
