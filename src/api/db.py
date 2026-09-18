"""The per-query log, on SQLite.

One table. Every search the API answers lands here as a row — live customer
searches and benchmark probes alike, told apart by `run_id` — and everything the
admin benchmark surface reports is an aggregate over it. Cost per query, p95
latency, recall@k and a run's history are all `SELECT`s, not a second store kept
in step with this one.

Why SQLite rather than `store.py`'s dict: cost and latency history is the one
piece of state that must outlive a reload. `--reload` drops process state on
every edit, and a cost ledger that resets when someone saves a file is not a
ledger.

Concurrency: one connection per thread (`check_same_thread` would otherwise bite
on FastAPI's threadpool), WAL so a benchmark writing rows does not block the
admin page reading them.
"""

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).parent / "data" / "fovea.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS query_log (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                  TEXT    NOT NULL,
    -- NULL for a live search; a benchmark run id for a probe. The whole
    -- benchmark surface is "group by this".
    run_id              TEXT,
    kind                TEXT    NOT NULL,
    query               TEXT    NOT NULL,
    index_name          TEXT    NOT NULL,
    mode                TEXT    NOT NULL,
    -- Which probe set this row came from. Recall against the `esci` probes and
    -- against `generated` are different numbers measuring different difficulty,
    -- so a run replayed from the log has to know which it was to be comparable.
    probe_source        TEXT,
    k                   INTEGER NOT NULL,
    num_candidates      INTEGER,
    hit_count           INTEGER NOT NULL DEFAULT 0,
    -- Wall clock for the whole request, then its two parts. embed_ms is the
    -- share that is ours rather than Elasticsearch's, which is the number that
    -- decides whether to move embedding off this box.
    latency_ms          REAL    NOT NULL,
    embed_ms            REAL,
    es_took_ms          REAL,
    embed_tokens        INTEGER,
    cost_usd            REAL,
    -- Benchmark probes only: a live search has no ground truth to score.
    expected_product_id TEXT,
    recall_at_k         REAL,
    reciprocal_rank     REAL,
    top_product_ids     TEXT,
    error               TEXT
);
CREATE INDEX IF NOT EXISTS query_log_ts     ON query_log (ts DESC);
CREATE INDEX IF NOT EXISTS query_log_run    ON query_log (run_id);
CREATE INDEX IF NOT EXISTS query_log_kind   ON query_log (kind, ts DESC);
"""

_local = threading.local()


def connect() -> sqlite3.Connection:
    """This thread's connection, opened on first use.

    A connection is not safe to share across threads, and FastAPI runs every
    `def` route on a different threadpool worker, so this is per-thread rather
    than one module-level handle.
    """
    existing = getattr(_local, "connection", None)
    if existing is not None:
        return existing

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    # WAL: a benchmark run writes a row per probe while the admin page polls
    # aggregates. Under the default journal those block each other.
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.executescript(SCHEMA)
    _migrate(connection)
    connection.commit()
    _local.connection = connection
    return connection


def _migrate(connection: sqlite3.Connection) -> None:
    """Add columns introduced after a database was first created.

    `CREATE TABLE IF NOT EXISTS` does nothing to an existing table, so a column
    added later has to be applied explicitly or every read of it fails on a
    database created before it existed. Old rows get NULL, which is honest: those
    queries really were logged without the column.
    """
    existing = {row["name"] for row in connection.execute("PRAGMA table_info(query_log)")}
    for column, definition in (("probe_source", "TEXT"),):
        if column not in existing:
            connection.execute(f"ALTER TABLE query_log ADD COLUMN {column} {definition}")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new_run_id() -> str:
    return f"bench_{uuid.uuid4().hex[:12]}"


# --- writes ---------------------------------------------------------------

_COLUMNS = (
    "ts", "run_id", "kind", "query", "index_name", "mode", "probe_source", "k",
    "num_candidates", "hit_count", "latency_ms", "embed_ms", "es_took_ms", "embed_tokens",
    "cost_usd", "expected_product_id", "recall_at_k", "reciprocal_rank", "top_product_ids",
    "error",
)


def log_query(**row: Any) -> int:
    """Insert one measured query. Unknown keys are a programming error, so they
    raise here rather than being silently dropped into nothing."""
    unknown = set(row) - set(_COLUMNS)
    if unknown:
        raise ValueError(f"unknown query_log columns: {sorted(unknown)}")

    row.setdefault("ts", now())
    if isinstance(row.get("top_product_ids"), list):
        row["top_product_ids"] = json.dumps(row["top_product_ids"])

    columns = [column for column in _COLUMNS if column in row]
    placeholders = ", ".join("?" for _ in columns)
    connection = connect()
    cursor = connection.execute(
        f"INSERT INTO query_log ({', '.join(columns)}) VALUES ({placeholders})",
        [row[column] for column in columns],
    )
    connection.commit()
    return int(cursor.lastrowid or 0)


def log_queries(rows: list[dict[str, Any]]) -> None:
    """Batch insert, one commit. A benchmark's rows go in together so a reader
    never sees half a run."""
    for row in rows:
        row.setdefault("ts", now())
        if isinstance(row.get("top_product_ids"), list):
            row["top_product_ids"] = json.dumps(row["top_product_ids"])
        unknown = set(row) - set(_COLUMNS)
        if unknown:
            raise ValueError(f"unknown query_log columns: {sorted(unknown)}")

    connection = connect()
    with connection:  # one transaction
        for row in rows:
            columns = [column for column in _COLUMNS if column in row]
            placeholders = ", ".join("?" for _ in columns)
            connection.execute(
                f"INSERT INTO query_log ({', '.join(columns)}) VALUES ({placeholders})",
                [row[column] for column in columns],
            )


# --- reads ----------------------------------------------------------------

# Percentiles in SQL, because pulling every row into Python to sort it stops
# being reasonable somewhere around the first few thousand queries. SQLite has no
# percentile function, so this is the order-by-offset form: sort the column, skip
# the fraction, take one.
_PERCENTILE = """
    (SELECT {column} FROM query_log {where} AND {column} IS NOT NULL
      ORDER BY {column}
      LIMIT 1 OFFSET MAX(0, CAST(
        (SELECT COUNT(*) FROM query_log {where} AND {column} IS NOT NULL) * {fraction} AS INTEGER) - 1))
"""


def _percentile(where: str, column: str, fraction: float) -> str:
    return _PERCENTILE.format(where=where, column=column, fraction=fraction)


def summarize(where: str, params: tuple = ()) -> dict[str, Any]:
    """Aggregate one slice of the log. `where` must start with `WHERE` and is
    interpolated, so it is only ever a literal from this module — never input."""
    # Every percentile subquery repeats `where`, so params are repeated to match.
    percentiles = {
        "p50": _percentile(where, "latency_ms", 0.50),
        "p90": _percentile(where, "latency_ms", 0.90),
        "p95": _percentile(where, "latency_ms", 0.95),
        "p99": _percentile(where, "latency_ms", 0.99),
        "took_p95": _percentile(where, "es_took_ms", 0.95),
    }
    selected = ", ".join(f"{sql} AS {name}" for name, sql in percentiles.items())
    sql = f"""
        SELECT
            COUNT(*)                          AS queries,
            MIN(ts)                           AS first_ts,
            MAX(ts)                           AS last_ts,
            AVG(latency_ms)                   AS mean_latency_ms,
            MIN(latency_ms)                   AS min_latency_ms,
            MAX(latency_ms)                   AS max_latency_ms,
            AVG(embed_ms)                     AS mean_embed_ms,
            AVG(es_took_ms)                   AS mean_took_ms,
            SUM(COALESCE(cost_usd, 0))        AS total_cost_usd,
            AVG(cost_usd)                     AS mean_cost_usd,
            SUM(COALESCE(embed_tokens, 0))    AS total_tokens,
            AVG(recall_at_k)                  AS recall_at_k,
            AVG(reciprocal_rank)              AS mrr,
            AVG(hit_count)                    AS mean_hits,
            SUM(CASE WHEN error IS NOT NULL THEN 1 ELSE 0 END) AS failures,
            {selected}
        FROM query_log {where}
    """
    # params for the outer query, then once per percentile subquery (each of
    # which mentions `where` twice: the value and its COUNT).
    repeated = params + params * (len(percentiles) * 2)
    row = connect().execute(sql, repeated).fetchone()
    return dict(row) if row else {}


def rows_for_run(run_id: str) -> list[dict[str, Any]]:
    cursor = connect().execute(
        "SELECT * FROM query_log WHERE run_id = ? ORDER BY id", (run_id,)
    )
    return [dict(row) for row in cursor.fetchall()]


def run_ids(limit: int = 50) -> list[str]:
    """Benchmark runs, newest first."""
    cursor = connect().execute(
        """SELECT run_id, MAX(ts) AS ts FROM query_log
           WHERE run_id IS NOT NULL
           GROUP BY run_id ORDER BY ts DESC, run_id DESC LIMIT ?""",
        (limit,),
    )
    return [row["run_id"] for row in cursor.fetchall()]


def recent_searches(limit: int = 20) -> list[dict[str, Any]]:
    """Live searches only — a benchmark's probes would swamp them."""
    cursor = connect().execute(
        """SELECT * FROM query_log WHERE run_id IS NULL
           ORDER BY id DESC LIMIT ?""",
        (limit,),
    )
    return [dict(row) for row in cursor.fetchall()]


def storage_bytes() -> int:
    """Size of the log itself, WAL included. Small, but it is the one storage
    number this process actually owns; the index's own size comes from _cat."""
    total = 0
    for suffix in ("", "-wal", "-shm"):
        path = DB_PATH.with_name(DB_PATH.name + suffix)
        if path.exists():
            total += path.stat().st_size
    return total
