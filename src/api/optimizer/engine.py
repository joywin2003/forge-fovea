r"""Bridge to the vendored measurement engine.

The expensive, subtle parts of measuring a vector index -- mapping introspection,
probe-vector collection, and exhaustive ``script_score`` ground truth with its disk
cache -- already exist and are tested in :mod:`.vendor.tuner`. This package reuses
them rather than reimplementing them, and adds the regression layer on top.

Import from here rather than reaching into ``vendor`` directly, so there is one
place to look when the engine underneath is swapped for a real client.
"""

import os
from pathlib import Path

from .vendor.kibana_benchmark import Client, index_path
from .vendor.tuner import (
    TuneError,
    cached_probes,
    collect_probes,
    ground_truth,
    percentile,
    profile_index,
)

VENDOR_DIR = Path(__file__).resolve().parent / "vendor"


class ConfigurationError(Exception):
    """The service is not configured to reach a cluster yet."""


def credentials_available():
    """Whether a client can be built without stopping to prompt.

    ``Client`` falls back to :func:`getpass.getpass` when it finds neither an API
    key nor a password. On a terminal that is a prompt; inside a web server it is
    a request that hangs forever holding a worker thread. Callers check this first
    and return a 503 that says what to set instead.
    """
    return bool(os.environ.get("ELASTICSEARCH_API_KEY") or os.environ.get("ELASTICSEARCH_PASSWORD"))


def build_client(args):
    if not credentials_available():
        raise ConfigurationError(
            "no Elasticsearch credentials: set ELASTICSEARCH_API_KEY, or "
            "ELASTICSEARCH_PASSWORD with ELASTICSEARCH_USER"
        )
    return Client(args)


__all__ = [
    "Client",
    "ConfigurationError",
    "TuneError",
    "VENDOR_DIR",
    "build_client",
    "cached_probes",
    "collect_probes",
    "credentials_available",
    "ground_truth",
    "index_path",
    "percentile",
    "profile_index",
]
