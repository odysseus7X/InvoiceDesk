"""Runs one invoice through the stages and saves each step as it happens, so the UI can show it live."""
import hashlib
import os
import time
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from . import db, extract, extract_llm, reader, refdata, rules

STAGES = [
    ("intake", "Receive file"),
    ("read", "Read document"),
    ("extract", "Pull out fields"),
    ("validate", "Check the invoice itself"),
    ("vendor", "Check vendor and bank"),
    ("duplicate", "Look for duplicates"),
    ("po", "Match to purchase order"),
    ("decision", "Decide"),
]
# Stages finish in milliseconds. A short pause lets a viewer follow them. Recorded times leave it out.
PACING_S = float(os.environ.get("STAGE_PACING_MS", "450")) / 1000
_WORST = {"reject": "fail", "review": "warn", "note": "warn"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_stages() -> list:
    return [{"key": k, "label": label, "status": "pending", "summary": None, "ms": None, "checks": [], "detail": None}
            for k, label in STAGES]


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Run:
    def __init__(self, run_id: str, stages: list):
        self.id, self.stages = run_id, stages
        self.work_ms = 0

    def _save(self, **extra):
        db.update_run(self.id, stages=self.stages, **extra)

    @contextmanager
    def stage(self, key: str):
        stage = next(s for s in self.stages if s["key"] == key)
        stage["status"] = "running"
        self._save()
        time.sleep(PACING_S)
        start = time.perf_counter()
        yield stage
        stage["ms"] = round((time.perf_counter() - start) * 1000)
        self.work_ms += stage["ms"]
        if stage["status"] == "running":
            outcomes = [_WORST.get(c["outcome"]) for c in stage["checks"]]
            stage["status"] = "fail" if "fail" in outcomes else "warn" if "warn" in outcomes else "done"
        self._save()


def _add_checks(stage: dict, checks: list):
    stage["checks"] += [asdict(c) for c in checks]
    bad = [c for c in checks if c.outcome in ("reject", "review", "note")]
    if bad:
        stage["summary"] = bad[0].message
    else:
        stage["summary"] = " ".join(c.message for c in checks) if len(checks) <= 2 else f"All {len(checks)} checks passed."


def _finish_stopped(run: Run, ex, check: rules.Check, status_from: str):
    """Ends a run early when the file cannot be read: remaining stages have nothing to work on."""
    seen = False
    for s in run.stages:
        if s["key"] == status_from:
            seen = True
            continue
        if seen and s["key"] != "decision":
            s["status"], s["summary"] = "skipped", "Skipped: nothing could be read from the file."
    with run.stage("decision") as stage:
        decision = rules.decide([check], ex, None, None)
        _add_checks(stage, [check])
        stage["summary"] = decision["headline"]
    _save_final(run, ex, decision)


def _save_final(run: Run, ex: dict, decision: dict):
    db.update_run(run.id, state="done", decision_status=decision["status"], final_status=decision["status"],
                  finished_at=now(), duration_ms=run.work_ms, stages=run.stages, decision=decision, extracted=ex,
                  vendor=ex.get("vendor_name"), invoice_number=ex.get("invoice_number"), total=ex.get("total"),
                  currency=ex.get("currency"), po_number=(decision.get("po_view") or {}).get("po_number") or ex.get("po_number"),
                  owner=decision.get("owner"))


def process(run_id: str):
    row = db.get_run(run_id)
    run = Run(run_id, row["stages"])
    db.update_run(run_id, state="running")
    try:
        _process(run, row)
    except Exception as exc:  # A system fault must never lead to an approval.
        check = rules.Check("SYSTEM", "Process completed", "review", f"The process hit an unexpected error ({type(exc).__name__}). Nothing was approved.", rules.AP)
        decision = rules.decide([check], {}, None, None)
        for s in run.stages:
            if s["status"] in ("running", "pending"):
                s["status"], s["summary"] = "fail" if s["status"] == "running" else "skipped", check.message if s["status"] == "running" else None
        _save_final(run, {}, decision)


def _process(run: Run, row: dict):
    ref = refdata.load()
    policy = ref.policy
    path = Path(row["file_path"])

    with run.stage("intake") as stage:
        size = path.stat().st_size
        sha = row["sha256"]
        stage["summary"] = f"{row['filename']}, {size / 1024:.0f} KB"
        stage["detail"] = {"sha256": sha, "size_bytes": size}

    with run.stage("read") as stage:
        try:
            doc = reader.read_pdf(path)
        except reader.ReadError as err:
            stage["status"], stage["summary"] = "fail", str(err)
            doc = None
            read_error = err
        else:
            read_error = None
            way = "Text layer found" if doc.method == "text_layer" else f"Scanned image: read by OCR, {doc.ocr_confidence:.0f}% average confidence"
            stage["summary"] = f"{way}, {doc.pages} page{'s' if doc.pages > 1 else ''}"
            stage["detail"] = {"method": doc.method, "pages": doc.pages, "ocr_confidence": doc.ocr_confidence, "text": doc.text}
    if doc is None:
        check = rules.Check("READABLE", "File can be read", "review", f"{read_error} A person needs to open it or ask the vendor to send it again.", rules.AP)
        _finish_stopped(run, {}, check, "read")
        return

    with run.stage("extract") as stage:
        base = 0.95 * (doc.ocr_confidence / 100 if doc.ocr_confidence is not None else 1)
        ex = extract.extract(doc.text, policy["buyer_name"], base_confidence=base)
        if extract_llm.available():
            try:
                ex = extract_llm.merge(ex, extract_llm.extract(doc.text), doc.text, base)
            except Exception as err:
                ex["notes"].append(f"Claude was not reachable ({type(err).__name__}), so rules alone read this invoice.")
        else:
            ex["notes"].append("Read by the rule parser. Set ANTHROPIC_API_KEY to add Claude for unfamiliar layouts.")
        found = sum(1 for k in ("vendor_name", "invoice_number", "invoice_date", "po_number", "total", "currency") if ex.get(k))
        stage["summary"] = f"{found} of 6 key fields found, {len(ex['line_items'])} line items"
        if ex["line_items"] == []:
            stage["summary"] = f"{found} of 6 key fields found; amounts are bundled with no itemised lines"
        stage["detail"] = {"method": ex["method"], "notes": ex["notes"]}
    db.update_run(run.id, extracted=ex, vendor=ex.get("vendor_name"), invoice_number=ex.get("invoice_number"),
                  total=ex.get("total"), currency=ex.get("currency"))

    checks = []
    with run.stage("validate") as stage:
        found = rules.check_document(ex, policy, extract.today())
        _add_checks(stage, found)
        checks += found

    with run.stage("vendor") as stage:
        vendor, found = rules.check_vendor(ex, ref)
        found += rules.check_bank(ex, vendor)
        _add_checks(stage, found)
        checks += found

    ledger = db.ledger_rows()
    with run.stage("duplicate") as stage:
        found = rules.check_duplicates(ex, vendor, row["sha256"], ledger, policy)
        _add_checks(stage, found)
        checks += found

    with run.stage("po") as stage:
        po_view, found = rules.check_po(ex, vendor, ref, ledger)
        _add_checks(stage, found)
        checks += found

    with run.stage("decision") as stage:
        decision = rules.decide(checks, ex, vendor, po_view)
        stage["summary"] = decision["headline"]
        stage["status"] = {"APPROVED": "done", "NEEDS_REVIEW": "warn", "REJECTED": "fail"}[decision["status"]]
        if decision["status"] != "REJECTED":
            net = (po_view or {}).get("this_invoice")
            if net is None:
                net = ex.get("total")
            state = "approved" if decision["status"] == "APPROVED" else "pending"
            db.add_ledger(run.id, rules._vendor_key(ex, vendor), ex, net, (po_view or {}).get("po_number"), row["sha256"], state)
    _save_final(run, ex, decision)
