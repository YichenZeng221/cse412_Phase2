"""The three agent tools from the Phase 1 spec, backed by PostgreSQL.

All database access goes through the read-only role (agent_ro by default).
Connection settings come from the standard PG* environment variables, like
data/verify_data.py. Every tool returns a JSON-serialisable dict.
"""
from __future__ import annotations

import datetime as dt
import decimal
import os
import re
from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row

MAX_ROWS = 200          # hard cap on rows returned to the model
MAX_CELL_CHARS = 300    # long text cells are truncated
STATEMENT_TIMEOUT_MS = 15_000

EXPECTED_MACHINES = ["a1", "a2", "b1", "b2", "c1", "c2", "d1", "d2", "e1", "e2", "f1", "g1"]

# --- connection ---------------------------------------------------------------


def connect() -> psycopg.Connection:
    return psycopg.connect(
        host=os.environ.get("PGHOST", "localhost"),
        port=os.environ.get("PGPORT", "5432"),
        dbname=os.environ.get("PGDATABASE", "cse412_team19"),
        user=os.environ.get("PGUSER", "agent_ro"),
        password=os.environ.get("PGPASSWORD"),
        autocommit=True,
        row_factory=dict_row,
        connect_timeout=5,
        options=f"-c default_transaction_read_only=on -c statement_timeout={STATEMENT_TIMEOUT_MS}",
    )


def _jsonable(v: Any) -> Any:
    if isinstance(v, decimal.Decimal):
        if not v.is_finite():
            return str(v)
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return str(v)
    if isinstance(v, str) and len(v) > MAX_CELL_CHARS:
        return v[:MAX_CELL_CHARS] + "…"
    return v


def _rows(rows: list[dict]) -> list[dict]:
    return [{k: _jsonable(v) for k, v in r.items()} for r in rows]


def ping() -> dict:
    """Cheap connectivity check for the sidebar status card."""
    import time
    t0 = time.perf_counter()
    try:
        with connect() as conn:
            conn.execute("SELECT 1")
        return {"ok": True, "ms": round((time.perf_counter() - t0) * 1000), "error": None}
    except Exception as e:
        first = (str(e).strip().splitlines() or [type(e).__name__])[0]
        return {"ok": False, "ms": None, "error": first[:80]}


# --- tool 1: get_database_schema ------------------------------------------------

SCHEMA_NOTES = [
    "experiment_code (e.g. '0-6-0-235') is the human-readable experiment name; experiment_id is a numeric key. "
    "Users may say 'E001': that is experiment_id 1 (experiments are numbered in sorted-code order).",
    "Machines/segments/transducers are component rows; machine, segment and transducer tables only hold component_id. "
    "Experiment -> trajectory -> component is the only link between an experiment and its machines.",
    "observation.value is TEXT. Numeric trajectories hold numbers, but message trajectories look like '{ 0.00685 }' "
    "and categorical ones hold phase labels. Casting value::numeric on all rows fails; filter by trajectory_type first, "
    "or parse with substring(value from '-?[0-9]+(?:\\.[0-9]+)?(?:[Ee][-+]?[0-9]+)?')::numeric. "
    "Some numeric values are the string 'Infinity' (Sigma and tN variables): exclude them from averages.",
    "The first observation of a trajectory usually has NULL logical_time. Order with "
    "ORDER BY logical_time NULLS FIRST, observation_id.",
    "observation is very large (millions of rows). Always filter by trajectory_id and use LIMIT.",
    "Throughput/turnaround per machine live in transducer components (trd1, trd2, tri1, tri2, trl1, trl2) as variables "
    "ThruputA..G and TurnAroundA..G. Prefer the get_bottleneck_machines tool for bottleneck questions.",
    "stage.component_id is NULL (not populated); stage membership is the digit at the end of a machine name (a1 = stage 1).",
    "simulation_steps is NULL for all experiments.",
]


def get_database_schema(table_name: Optional[str] = None) -> dict:
    with connect() as conn:
        cols = conn.execute(
            """SELECT table_name, column_name, data_type, is_nullable, ordinal_position
               FROM information_schema.columns
               WHERE table_schema = 'public' ORDER BY table_name, ordinal_position"""
        ).fetchall()
        cons = conn.execute(
            """SELECT conrelid::regclass::text AS tbl, contype, pg_get_constraintdef(oid) AS definition
               FROM pg_constraint
               WHERE connamespace = 'public'::regnamespace AND contype IN ('p','f','u')
               ORDER BY 1, 2"""
        ).fetchall()
        counts = {
            r["relname"]: int(r["n_live_tup"])
            for r in conn.execute("SELECT relname, n_live_tup FROM pg_stat_user_tables WHERE schemaname='public'")
        }
    tables: dict[str, dict] = {}
    for c in cols:
        t = tables.setdefault(
            c["table_name"],
            {"columns": [], "primary_key": None, "foreign_keys": [], "unique": [], "approx_rows": counts.get(c["table_name"])},
        )
        t["columns"].append(
            {"name": c["column_name"], "type": c["data_type"], "nullable": c["is_nullable"] == "YES"}
        )
    for c in cons:
        t = tables.get(c["tbl"].replace("public.", ""))
        if not t:
            continue
        if c["contype"] == "p":
            t["primary_key"] = c["definition"]
        elif c["contype"] == "f":
            t["foreign_keys"].append(c["definition"])
        else:
            t["unique"].append(c["definition"])
    if table_name:
        key = table_name.strip().lower().removeprefix("public.")
        if key not in tables:
            return {"error": f"Unknown table '{table_name}'.", "available_tables": sorted(tables)}
        return {"tables": {key: tables[key]}, "notes": SCHEMA_NOTES}
    return {"tables": tables, "notes": SCHEMA_NOTES}


# --- tool 2: execute_sql --------------------------------------------------------

_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|call|do|vacuum|analyze|"
    r"refresh|reindex|cluster|lock|listen|notify|prepare|execute|merge|comment|"
    r"pg_sleep|pg_read_file|pg_ls_dir|lo_import|lo_export|dblink|set_config)\b",
    re.IGNORECASE,
)


def _strip_sql(q: str) -> str:
    q = re.sub(r"/\*.*?\*/", " ", q, flags=re.S)
    q = re.sub(r"--[^\n]*", " ", q)
    return q.strip()


def validate_select(query: str) -> str:
    """Return the cleaned query or raise ValueError. Second layer after the read-only role."""
    q = _strip_sql(query).rstrip(";").strip()
    if not q:
        raise ValueError("Empty query.")
    if ";" in q:
        raise ValueError("Only a single statement is allowed.")
    if not re.match(r"(?is)^(select|with)\b", q):
        raise ValueError("Only SELECT queries (optionally starting with WITH) are allowed.")
    # Ignore string literals when scanning for forbidden words.
    no_literals = re.sub(r"'(?:[^']|'')*'", "''", q)
    m = _FORBIDDEN.search(no_literals)
    if m:
        raise ValueError(f"Forbidden keyword in query: {m.group(1)}")
    return q


def execute_sql(query: str) -> dict:
    try:
        q = validate_select(query)
    except ValueError as e:
        return {"error": str(e)}
    wrapped = f"SELECT * FROM ({q}) AS agent_q LIMIT {MAX_ROWS + 1}"
    try:
        with connect() as conn:
            rows = conn.execute(wrapped).fetchall()
    except psycopg.errors.QueryCanceled:
        return {"error": f"Query exceeded the {STATEMENT_TIMEOUT_MS // 1000}s timeout. Add filters (e.g. trajectory_id) or a smaller scope."}
    except psycopg.Error as e:
        return {"error": f"{type(e).__name__}: {e}".strip()}
    truncated = len(rows) > MAX_ROWS
    rows = rows[:MAX_ROWS]
    return {
        "row_count": len(rows),
        "truncated": truncated,
        "columns": list(rows[0].keys()) if rows else [],
        "rows": _rows(rows),
    }


# --- tool 3: get_bottleneck_machines ------------------------------------------------

_BOTTLENECK_SQL = r"""
WITH exp AS (
    SELECT experiment_id, experiment_code FROM experiment
    WHERE experiment_code = %(key)s OR experiment_id::text = %(key)s
    LIMIT 1
), vars AS (
    SELECT t.trajectory_id, c.component_name AS transducer,
           lower(right(t.variable_name, 1)) || right(c.component_name, 1) AS machine
    FROM exp
    JOIN trajectory t ON t.experiment_id = exp.experiment_id
    JOIN component c ON c.component_id = t.component_id
    WHERE c.component_name ~ '^tr[dil][12]$'
      AND t.variable_name ~ %(pattern)s
)
SELECT exp.experiment_id, exp.experiment_code, v.machine, v.transducer, o.logical_time, o.value,
       substring(o.value from '-?[0-9]+(?:\.[0-9]+)?(?:[Ee][-+]?[0-9]+)?')::numeric AS metric_value
FROM exp
LEFT JOIN vars v ON TRUE
LEFT JOIN LATERAL (
    SELECT logical_time, value FROM observation ob
    WHERE ob.trajectory_id = v.trajectory_id AND ob.value ~ '[0-9]'
    ORDER BY logical_time DESC NULLS LAST, observation_id DESC
    LIMIT 1
) o ON TRUE
"""


def _resolve_key(experiment_id: str) -> str:
    key = str(experiment_id).strip()
    m = re.fullmatch(r"[Ee]0*(\d+)", key)  # 'E001' -> '1'
    return m.group(1) if m else key


def get_bottleneck_machines(experiment_id: str, metric: str) -> dict:
    metric = (metric or "").strip().lower()
    if metric not in ("turnaround", "throughput"):
        return {"error": "metric must be 'turnaround' or 'throughput'."}
    pattern = r"^Thruput[A-G]$" if metric == "throughput" else r"^TurnAround[A-G]$"
    try:
        with connect() as conn:
            rows = conn.execute(_BOTTLENECK_SQL, {"key": _resolve_key(experiment_id), "pattern": pattern}).fetchall()
    except psycopg.errors.QueryCanceled:
        return {"error": "Query timed out."}
    except psycopg.Error as e:
        return {"error": f"{type(e).__name__}: {e}".strip()}
    if not rows:
        return {"error": f"No experiment matches '{experiment_id}'. Use an experiment_code like '0-6-0-235' or a numeric experiment_id."}

    meta = rows[0]
    found = [
        {
            "machine": r["machine"],
            "transducer": r["transducer"],
            "value": _jsonable(r["metric_value"]),
            "recorded_at_time": _jsonable(r["logical_time"]),
        }
        for r in rows
        if r["machine"] and r["metric_value"] is not None
    ]
    used = [r for r in found if r["value"] and r["value"] > 0]
    unused = [r["machine"] for r in found if not r["value"]]
    # Throughput: lowest is worst. Turnaround: highest is worst.
    used.sort(key=lambda r: r["value"], reverse=(metric == "turnaround"))
    for i, r in enumerate(used, 1):
        r["rank"] = i
    missing = sorted(set(EXPECTED_MACHINES) - {r["machine"] for r in found})

    notes = [
        "Throughput comes from the one-row ThruputX summary message; turnaround from the last TurnAroundX message "
        "(not compute_Thru_*, which decays after production stops).",
        "Machines with zero throughput/turnaround received no work and are listed under 'unused', not as bottlenecks.",
    ]
    if missing:
        notes.append(
            f"Metrics unavailable for {', '.join(missing)} (source transducer file missing in this experiment). "
            "These machines are excluded and could be the true bottleneck."
        )
    return {
        "experiment_id": meta["experiment_id"],
        "experiment_code": meta["experiment_code"],
        "metric": metric,
        "definition": "lowest throughput" if metric == "throughput" else "highest turnaround",
        "bottleneck": used[0] if used else None,
        "ranking": used,
        "unused_machines": unused,
        "metrics_unavailable_for": missing,
        "notes": notes,
    }


# --- dispatcher ----------------------------------------------------------------

def run_tool(name: str, args: dict) -> dict:
    try:
        if name == "get_database_schema":
            return get_database_schema(args.get("table_name"))
        if name == "execute_sql":
            return execute_sql(args.get("query", ""))
        if name == "get_bottleneck_machines":
            return get_bottleneck_machines(args.get("experiment_id", ""), args.get("metric", ""))
        return {"error": f"Unknown tool '{name}'."}
    except psycopg.OperationalError as e:
        return {"error": f"Database connection failed: {e}".strip()}
