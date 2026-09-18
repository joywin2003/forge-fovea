r"""Bridge to the measurement engine in ``../results``.

The expensive, subtle parts of measuring a vector index -- mapping introspection,
probe-vector collection, and exhaustive ``script_score`` ground truth with its disk
cache -- already exist and are tested in ``results/tuner.py``. This package reuses
them rather than reimplementing them, and adds the regression layer on top.

Import from here so the ``sys.path`` insertion happens exactly once.
"""

import os
import sys
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"
if str(RESULTS_DIR) not in sys.path:
    sys.path.insert(0, str(RESULTS_DIR))

# Credentials for the local single-node development cluster, baked in so nothing in
# this package ever stops to prompt. ``setdefault``: a password already in the
# environment still wins, so pointing at another cluster needs no code change.
# This is a plaintext credential in the repository -- rotate it if this tree is ever
# shared or published.
LOCAL_ELASTIC_PASSWORD = "llvik9x=dooc6e*bVg0h"
os.environ.setdefault("ELASTICSEARCH_PASSWORD", LOCAL_ELASTIC_PASSWORD)

from kibana_benchmark import Client, index_path  # noqa: E402
from tuner import (  # noqa: E402
    TuneError,
    cached_probes,
    collect_probes,
    ground_truth,
    percentile,
    profile_index,
)

__all__ = [
    "Client",
    "LOCAL_ELASTIC_PASSWORD",
    "RESULTS_DIR",
    "TuneError",
    "cached_probes",
    "collect_probes",
    "ground_truth",
    "index_path",
    "percentile",
    "profile_index",
]
