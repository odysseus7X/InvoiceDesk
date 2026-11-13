"""Runs the real sample PDFs through the real pipeline, in demo order."""
import json
import shutil
import uuid
from pathlib import Path

import pytest

from app import db, pipeline

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
SCENARIOS = json.loads((SAMPLES / "scenarios.json").read_text())


def run_sample(file: str) -> dict:
    run_id = uuid.uuid4().hex[:8]
    dest = db.UPLOADS / f"{run_id}.pdf"
    db.connect()
    shutil.copy(SAMPLES / file, dest)
    db.insert_run(id=run_id, filename=file, file_path=str(dest), sha256=pipeline.sha256_of(dest), state="queued",
                  created_at=pipeline.now(), stages=pipeline.new_stages())
    pipeline.process(run_id)
    return db.get_run(run_id)


@pytest.fixture(scope="module")
def results():
    db.connect()
    db.reset()
    return {s["key"]: run_sample(s["file"]) for s in SCENARIOS}


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s["key"])
def test_expected_decision(results, scenario):
    run = results[scenario["key"]]
    reasons = [r["message"] for r in run["decision"]["reasons"]]
    assert run["decision_status"] == scenario["expected"], reasons


def ids(run, outcome):
    return {c["id"] for c in run["decision"]["checks"] if c["outcome"] == outcome}


def test_each_sample_stops_for_the_intended_reason_only(results):
    assert ids(results["happy"], "review") == set() and ids(results["happy"], "note") == set()
    assert ids(results["tolerance"], "note") == {"AMOUNT"}
    assert ids(results["split3"], "review") == {"AMOUNT"}
    assert ids(results["scan"], "review") == {"PO-FOUND"}
    assert ids(results["duplicate"], "review") == {"DUPLICATE"}
    assert ids(results["bank"], "review") == {"BANK"}
    assert ids(results["missing"], "reject") == {"REQ-FIELDS"}


def test_extracted_fields(results):
    happy = results["happy"]["extracted"]
    assert (happy["vendor_name"], happy["invoice_number"], happy["invoice_date"]) == ("Northgate Office Supply Co.", "NG-58213", "2026-10-28")
    assert (happy["po_number"], happy["subtotal"], happy["tax_amount"], happy["total"]) == ("PO-4460", 3240.0, 267.3, 3507.3)
    assert len(happy["line_items"]) == 3


def test_scan_read_by_ocr_and_net_of_embedded_vat(results):
    run = results["scan"]
    read = next(s for s in run["stages"] if s["key"] == "read")
    assert read["detail"]["method"] == "ocr"
    assert run["extracted"]["invoice_number"] == "KP/26/0933"
    assert run["extracted"]["total"] == 5760.0
    assert run["decision"]["po_view"]["po_number"] == "PO-4488"
    assert run["decision"]["po_view"]["this_invoice"] == 4800.0


def test_split_po_running_total(results):
    view = results["split3"]["decision"]["po_view"]
    assert (view["billed"], view["this_invoice"], view["po_net"]) == (48000.0, 18000.0, 60000.0)


def test_bank_change_gets_no_email_reply(results):
    decision = results["bank"]["decision"]
    assert decision["owner"] == "Treasury" and decision["email"] is None
    assert "+1 617 555 0160" in decision["next_action"]
    assert "0999" not in decision["next_action"]


def test_rejected_has_vendor_email(results):
    assert "corrected invoice" in results["missing"]["decision"]["email"]["body"]
    assert results["missing"]["decision"]["email"]["to"] == "office@larkspurclean.example"


def test_same_file_twice_is_rejected_then_nothing_posted(results):
    before = len(db.ledger_rows())
    again = run_sample("01_northgate_clean.pdf")
    assert again["decision_status"] == "REJECTED"
    assert "DUPLICATE" in ids(again, "reject")
    assert len(db.ledger_rows()) == before


def test_damaged_pdf_is_held_not_crashed():
    run_id = uuid.uuid4().hex[:8]
    dest = db.UPLOADS / f"{run_id}.pdf"
    dest.write_bytes(b"%PDF-1.4 this is not really a pdf")
    db.insert_run(id=run_id, filename="bad.pdf", file_path=str(dest), sha256="x" + run_id, state="queued",
                  created_at=pipeline.now(), stages=pipeline.new_stages())
    pipeline.process(run_id)
    run = db.get_run(run_id)
    assert run["decision_status"] == "NEEDS_REVIEW" and run["state"] == "done"
