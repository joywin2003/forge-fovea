r"""On-disk memory of measured configurations, so repeat runs get cheaper and smarter.

Every ``(config -> recall, latency)`` row measured against an index is appended here.
The next run seeds its regression surface with them, so a second call starts with
thirty points instead of twelve and can skip most of the design stage.

Rows are only reusable under an identical *measurement contract*: same index, field,
k, probe vectors, and repeat counts. Recall against a different probe set is a
different number, and latency measured with a different repeat count has different
noise, so mixing them would quietly corrupt the surface. The signature enforces that;
a changed contract simply starts a new group in the same file.
"""

import hashlib
import json
from pathlib import Path

STORE_DIR = Path(__file__).with_name("measurements")


def signature(profile, probes, k, repeats, warmup):
    """Identity of the measurement contract these rows were produced under."""
    payload = json.dumps(
        [
            profile["index"],
            profile["field"],
            profile["similarity"],
            profile["index_type"],
            k,
            repeats,
            warmup,
            [round(value, 6) for probe in probes for value in probe["vector"][:8]],
            len(probes),
        ],
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


def path_for(profile, store_dir=None):
    # Resolved on each call, not bound as a default at import time, so STORE_DIR
    # stays redirectable by a caller that needs the rows somewhere else.
    store_dir = store_dir or STORE_DIR
    index_hash = hashlib.sha256(profile["index"].encode()).hexdigest()[:16]
    return Path(store_dir) / f"{index_hash}-{profile['field']}.json"


def load(profile, signature_value, store_dir=None):
    """Previously measured rows matching this measurement contract."""
    path = path_for(profile, store_dir)
    if not path.exists():
        return []
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    return [row for row in saved.get("rows", []) if row.get("signature") == signature_value]


def save(profile, signature_value, rows, store_dir=None):
    """Merge rows in, keeping the most recent measurement of each configuration."""
    path = path_for(profile, store_dir)
    existing = []
    if path.exists():
        try:
            existing = json.loads(path.read_text()).get("rows", [])
        except (OSError, ValueError):
            existing = []
    merged = {}
    for row in existing + [{**row, "signature": signature_value} for row in rows]:
        merged[(row.get("signature"), json.dumps(row["config"], sort_keys=True))] = row
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"index": profile["index"], "field": profile["field"], "rows": list(merged.values())}
    path.write_text(json.dumps(payload, indent=1))
    return len(merged)


def forget(profile, store_dir=None):
    path = path_for(profile, store_dir)
    if path.exists():
        path.unlink()
        return True
    return False
