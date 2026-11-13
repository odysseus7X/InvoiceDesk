"""SQLite storage for runs and the invoice ledger."""
import json
import os
import sqlite3
import threading
from pathlib import Path

from . import refdata
from .rules import norm_invoice_number

RUNTIME = Path(os.environ.get("RUNTIME_DIR", Path(__file__).resolve().parent.parent / "runtime"))
UPLOADS = RUNTIME / "uploads"
DB_PATH = RUNTIME / "app.db"
_lock = threading.RLock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, filename TEXT, file_path TEXT, sha256 TEXT, scenario TEXT,
  state TEXT, decision_status TEXT, final_status TEXT, created_at TEXT, finished_at TEXT, duration_ms INTEGER,
  vendor TEXT, invoice_number TEXT, total REAL, currency TEXT, po_number TEXT, owner TEXT,
  stages TEXT, extracted TEXT, decision TEXT, review TEXT
);
CREATE TABLE IF NOT EXISTS ledger (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, vendor_key TEXT, vendor_name TEXT, invoice_number TEXT,
  invoice_date TEXT, currency TEXT, net REAL, total REAL, po_number TEXT, sha256 TEXT, state TEXT, source TEXT
);
"""
JSON_COLS = ("stages", "extracted", "decision", "review")


def connect():
    global _conn
    if _conn is None:
        UPLOADS.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
        if not _conn.execute("SELECT 1 FROM ledger LIMIT 1").fetchone():
            _seed()
        # A restart can leave a run unfinished. Hold it rather than leave it spinning.
        for row in _conn.execute("SELECT id FROM runs WHERE state IN ('queued','running')").fetchall():
            _conn.execute("UPDATE runs SET state='failed', decision_status='NEEDS_REVIEW', final_status='NEEDS_REVIEW' WHERE id=?", (row["id"],))
        _conn.commit()
    return _conn


def _seed():
    for r in refdata.read_seed_ledger():
        _conn.execute(
            "INSERT INTO ledger (vendor_key,vendor_name,invoice_number,invoice_date,currency,net,total,po_number,state,source) "
            "VALUES (?,?,?,?,?,?,?,?, 'approved','history')",
            (r["vendor_id"], r["vendor_name"], r["invoice_number"], r["invoice_date"], r["currency"],
             float(r["net_amount"]), float(r["total"]), r["po_number"]))


def reset():
    with _lock:
        c = connect()
        c.execute("DELETE FROM runs")
        c.execute("DELETE FROM ledger")
        _seed()
        c.commit()
    for path in UPLOADS.glob("*"):
        path.unlink(missing_ok=True)


def _row(row):
    if row is None:
        return None
    d = dict(row)
    for col in JSON_COLS:
        d[col] = json.loads(d[col]) if d[col] else None
    return d


def insert_run(**fields):
    with _lock:
        c = connect()
        names = ",".join(fields)
        c.execute(f"INSERT INTO runs ({names}) VALUES ({','.join('?' * len(fields))})", list(_dump(fields).values()))
        c.commit()


def update_run(run_id: str, **fields):
    with _lock:
        c = connect()
        sets = ",".join(f"{k}=?" for k in fields)
        c.execute(f"UPDATE runs SET {sets} WHERE id=?", [*_dump(fields).values(), run_id])
        c.commit()


def _dump(fields: dict) -> dict:
    return {k: (json.dumps(v) if k in JSON_COLS and v is not None else v) for k, v in fields.items()}


def get_run(run_id: str):
    with _lock:
        return _row(connect().execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())


def list_runs(limit: int = 500):
    with _lock:
        rows = connect().execute(
            "SELECT id,filename,scenario,state,decision_status,final_status,created_at,finished_at,duration_ms,vendor,"
            "invoice_number,total,currency,po_number,owner FROM runs ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def ledger_rows():
    with _lock:
        return [dict(r) for r in connect().execute("SELECT * FROM ledger").fetchall()]


def add_ledger(run_id, vendor_key, ex, net, po_number, sha256, state):
    with _lock:
        c = connect()
        c.execute(
            "INSERT INTO ledger (run_id,vendor_key,vendor_name,invoice_number,invoice_date,currency,net,total,po_number,sha256,state,source) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?, 'run')",
            (run_id, vendor_key, ex.get("vendor_name"), ex.get("invoice_number"), ex.get("invoice_date"), ex.get("currency"),
             net, ex.get("total"), po_number, sha256, state))
        c.commit()


def set_ledger_state(run_id: str, state: str):
    with _lock:
        c = connect()
        c.execute("UPDATE ledger SET state=? WHERE run_id=?", (state, run_id))
        c.commit()
