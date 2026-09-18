"""Process state for the optimizer: the cluster client, the run lock, fitted models.

Module-level rather than `app.state`, matching `store.py` one directory up: it
dies on reload and does not survive multiple uvicorn workers. That is a real
constraint here rather than a scaffold shortcut — `LOCK` only serialises runs
within one process, so this service wants exactly one worker until the lock
moves somewhere shared.
"""

import os
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

from .engine import build_client, credentials_available

SERVICE = "knn-recall-latency-optimizer"

_CLIENT = None
_CLIENT_LOCK = threading.Lock()

# One optimization at a time. Not politeness: latency is half the objective, and
# two overlapping runs would each measure the other's load.
LOCK = threading.Lock()

# Fitted surrogates by (index, field, k), so /predict and /model can answer
# without re-measuring. Lost on restart, which is correct — a surface fitted
# against a cluster this process can no longer vouch for should not be served.
MODELS: dict[tuple[str, str, int], dict] = {}


def cluster_args():
    """Connection settings, read fresh so a changed .env needs only a restart."""
    return SimpleNamespace(
        url=os.environ.get("ELASTICSEARCH_URL", "https://localhost:9200"),
        user=os.environ.get("ELASTICSEARCH_USER", "elastic"),
        ca_cert=os.environ.get("ELASTICSEARCH_CA_CERT") or None,
        # Local development clusters serve HTTPS with a self-signed certificate.
        # Set ELASTICSEARCH_INSECURE=0 against a cluster with a real one.
        insecure=os.environ.get("ELASTICSEARCH_INSECURE", "1").lower() not in ("0", "false", "no"),
        timeout=float(os.environ.get("ELASTICSEARCH_TIMEOUT", 900)),
    )


def client():
    """The Elasticsearch client, built on first use.

    Lazily, because the API must start and serve `/search` and `/documents` on a
    machine with no cluster configured. The optimizer routes are the only ones
    that need it, and they are the only ones that fail without it.
    """
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is None:
            _CLIENT = build_client(cluster_args())
        return _CLIENT


def configured():
    return credentials_available()


def token():
    """Optional shared secret, on top of the admin role guard."""
    return os.environ.get("TUNER_TOKEN")


def remember(result, surrogate):
    MODELS[(result["index"], result["field"], result["k"])] = {
        "surrogate": surrogate,
        "field": result["field"],
        "fitted_at": datetime.now(timezone.utc).isoformat(),
        "objective": result["objective"],
    }


def forget_models(index):
    for key in [key for key in MODELS if key[0] == index]:
        del MODELS[key]


def log(message):
    print(f"[{datetime.now():%H:%M:%S}] [{SERVICE}] {message}", flush=True)
