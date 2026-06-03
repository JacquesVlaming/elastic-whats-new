"""
Elasticsearch client factory.

Reads connection config from environment variables (or a .env file):

  ES_URL        Full URL, e.g. https://my-deployment.es.us-east-1.aws.cloud.es.io
                Defaults to http://localhost:9200
  ES_API_KEY    Base64-encoded API key  (preferred)
  ES_USER       Username for basic auth (default: elastic)
  ES_PASSWORD   Password for basic auth (used when ES_API_KEY is not set)
"""

import os
from pathlib import Path
from elasticsearch import Elasticsearch

# Load .env if present (never mandatory)
_env_file = Path(__file__).parent / ".env"
if _env_file.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(_env_file)
    except ImportError:
        pass


def get_client() -> Elasticsearch | None:
    """
    Return a connected Elasticsearch client, or None if unreachable.
    Does NOT raise — callers must handle the None case.
    """
    url = os.getenv("ES_URL", "http://localhost:9200")
    api_key = os.getenv("ES_API_KEY", "").strip()
    user = os.getenv("ES_USER", "elastic")
    password = os.getenv("ES_PASSWORD", "").strip()

    kwargs: dict = {
        "request_timeout": 10,
        "retry_on_timeout": False,
        "max_retries": 1,
    }

    try:
        if api_key:
            client = Elasticsearch(url, api_key=api_key, **kwargs)
        elif password:
            client = Elasticsearch(url, basic_auth=(user, password), **kwargs)
        else:
            client = Elasticsearch(url, **kwargs)

        client.info()  # connectivity check
        return client
    except Exception:
        return None


def client_info(client: Elasticsearch) -> dict:
    """Return cluster name and ES version string."""
    try:
        info = client.info()
        return {
            "cluster": info["cluster_name"],
            "version": info["version"]["number"],
        }
    except Exception:
        return {}
