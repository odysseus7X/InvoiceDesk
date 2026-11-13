"""Cases that have no sample PDF, and the guards that keep a wrong number away from an approval."""
from datetime import date
from types import SimpleNamespace

from app import extract, extract_llm, refdata, rules

REF = refdata.load()
POLICY = REF.policy
V5 = REF.vendor_by_id("V005")


def inv(**kw):
    base = {"vendor_name": "Harbor Industrial Parts Inc.", "invoice_number": "X-1", "invoice_date": "2026-11-01", "currency": "USD",
            "po_number": "PO-4502", "subtotal": 100.0, "tax_amount": None, "total": 100.0, "line_items": [], "confidence": {}, "document_type": "invoice"}
    return {**base, **kw}


def row(**kw):
    return {"vendor_key": "V005", "invoice_number": "X-9", "invoice_date": "2026-01-01", "total": 500.0, "net": 500.0, "po_number": None,
            "state": "approved", "sha256": None, **kw}


def outcome(checks, check_id):
    return next(c.outcome for c in checks if c.id == check_id)


def test_number_formats_count_as_same_invoice():
    assert rules.norm_invoice_number("INV-00882") == rules.norm_invoice_number("inv 882") == rules.norm_invoice_number("#882")
    assert rules.norm_invoice_number("AB-1O2") == rules.norm_invoice_number("AB102")


def test_reformatted_number_is_rejected_as_duplicate():
    checks = rules.check_duplicates(inv(invoice_number="INV 00882"), V5, "h", [row(invoice_number="INV-882")], POLICY)
    assert checks[0].outcome == "reject"


def test_recurring_same_amount_is_not_a_duplicate():
    checks = rules.check_duplicates(inv(invoice_number="2026-11", total=500.0), V5, "h", [row(invoice_number="2026-10", invoice_date="2026-10-01")], POLICY)
    assert checks[0].outcome == "pass"


def test_rejected_invoice_can_be_resubmitted():
    checks = rules.check_duplicates(inv(invoice_number="X-9"), V5, "h", [row(state="rejected")], POLICY)
    assert checks[0].outcome == "pass"


def test_lookalike_vendor_is_not_accepted():
    vendor, checks = rules.check_vendor(inv(vendor_name="Harbour Industrial Parts Ltd"), REF)
    assert vendor is None and checks[0].outcome == "review" and "lookalike" in checks[0].message


def test_blocked_vendor_is_rejected():
    _, checks = rules.check_vendor(inv(vendor_name="Drayton Metals Corp."), REF)
    assert checks[0].outcome == "reject"


def test_closed_po_is_held():
    _, checks = rules.check_po(inv(vendor_name="Northgate", po_number="PO-4390", subtotal=500.0, total=500.0), REF.vendor_by_id("V001"), REF, [])
    assert outcome(checks, "PO-OPEN") == "review"


def test_po_from_other_vendor_is_held():
    _, checks = rules.check_po(inv(po_number="PO-4460", subtotal=500.0, total=500.0), V5, REF, [])
    assert outcome(checks, "PO-VENDOR") == "review"


def test_other_currency_is_not_compared_as_a_number():
    view, checks = rules.check_po(inv(currency="EUR", subtotal=14800.0, total=14800.0), V5, REF, [])
    assert outcome(checks, "CURRENCY") == "review" and view["this_invoice"] is None


def test_tolerance_is_the_smaller_of_percent_and_fixed():
    # 2% of 14,800 is 296, so the fixed $250 limit applies.
    _, ok = rules.check_po(inv(subtotal=15040.0, total=15040.0), V5, REF, [])
    _, over = rules.check_po(inv(subtotal=15060.0, total=15060.0), V5, REF, [])
    assert outcome(ok, "AMOUNT") == "note" and outcome(over, "AMOUNT") == "review"


def test_held_invoices_count_toward_the_po():
    _, checks = rules.check_po(inv(subtotal=8000.0, total=8000.0), V5, REF, [row(po_number="PO-4502", net=8000.0, state="pending")])
    assert outcome(checks, "AMOUNT") == "review"


def test_two_equal_pos_are_not_guessed():
    ref = refdata.RefData(REF.vendors, REF.pos + [{**REF.po("PO-4502"), "po_number": "PO-9999"}], POLICY)
    view, checks = rules.check_po(inv(po_number=None, subtotal=14800.0, total=14800.0), V5, ref, [])
    assert view is None and "did not pick" in checks[0].message


def test_wrong_tax_rate_is_held():
    _, checks = rules.check_po(inv(subtotal=14800.0, tax_amount=2960.0, total=17760.0), V5, REF, [])
    assert outcome(checks, "TAX") == "review"


def test_limit_holds_large_invoice():
    _, checks = rules.check_po(inv(po_number="PO-4471", vendor_name="Alder & Finch", subtotal=59000.0, total=59000.0), REF.vendor_by_id("V002"), REF, [])
    assert outcome(checks, "LIMIT") == "review"


def test_bad_sums_and_dates():
    bad = rules.check_document(inv(subtotal=90.0, total=100.0), POLICY, date(2026, 11, 7))
    assert outcome(bad, "ARITHMETIC") == "review"
    assert outcome(rules.check_document(inv(invoice_date="2027-03-01"), POLICY, date(2026, 11, 7)), "DATE") == "review"
    assert outcome(rules.check_document(inv(invoice_date="2025-01-01"), POLICY, date(2026, 11, 7)), "DATE") == "review"


def test_low_confidence_cannot_auto_approve():
    checks = rules.check_document(inv(confidence={"total": 0.4}), POLICY, date(2026, 11, 7))
    assert outcome(checks, "READ-CONF") == "review"


def test_credit_note_is_held():
    assert extract.extract("Vendor Co Inc\nCREDIT NOTE\nInvoice No: 1234\nTotal: 50.00")["document_type"] == "credit_note"


def test_amount_and_date_parsing():
    assert extract.parse_amount("1.234,50") == 1234.5 and extract.parse_amount("$1,234.50") == 1234.5
    assert extract.parse_date("03/04/2026", day_first=True) == ("2026-04-03", True)
    assert extract.parse_date("03/04/2026") == ("2026-03-04", True)
    assert extract.parse_date("25/12/2026") == ("2026-12-25", False)
    assert extract.parse_date("Oct 5, 2026") == ("2026-10-05", False)


def test_po_box_is_not_a_po():
    assert extract.extract("Acme Inc\nInvoice No: A1\nPO Box 1234\nTotal: 5.00")["po_number"] is None
    assert extract.extract("Acme Inc\nInvoice No: A1\nP0-4488\nTotal: 5.00")["po_number"] == "PO-4488"


DOC = "Acme Inc Invoice No: A1 PO-4502 Total: 100.00"


def rule_fields():
    return extract.extract(DOC.replace(" Invoice", "\nInvoice").replace(" PO", "\nPO").replace(" Total", "\nTotal"))


def test_claude_value_not_in_document_is_thrown_away():
    merged = extract_llm.merge(rule_fields(), {"total": 999.0}, DOC)
    assert merged["total"] == 100.0 and any("not in the document" in n for n in merged["notes"])


def test_two_readers_disagreeing_lowers_confidence():
    merged = extract_llm.merge(rule_fields(), {"invoice_number": "4502"}, DOC)
    assert merged["confidence"]["invoice_number"] == 0.5


def test_claude_response_is_read_from_tool_call():
    block = SimpleNamespace(type="tool_use", input={"total": 100.0})
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: SimpleNamespace(content=[block])))
    assert extract_llm.extract(DOC, client=client) == {"total": 100.0}


def test_line_total_column_is_not_the_invoice_total():
    text = "Acme Inc\nInvoice No: A1\nItem Qty Rate Line total\nWidget 1 5.00 5.00\nGadget 1 7.00 7.00\nTotal 12.00"
    assert extract.extract(text)["total"] == 12.0


def test_claude_date_and_rate_must_be_supported_by_document():
    merged = extract_llm.merge(rule_fields(), {"invoice_date": "2031-01-01", "tax_rate": 37.0}, DOC)
    assert merged.get("invoice_date") is None and merged.get("tax_rate") is None


def test_unreachable_claude_falls_back_to_rules(tmp_path, monkeypatch):
    import shutil
    from pathlib import Path
    from app import db, pipeline

    def fail(*a, **k):
        raise ConnectionError("no network")
    monkeypatch.setattr(extract_llm, "available", lambda: True)
    monkeypatch.setattr(extract_llm, "extract", fail)
    db.connect()
    dest = db.UPLOADS / "llmfail.pdf"
    shutil.copy(Path(__file__).parent.parent / "samples" / "02_cobalt_close_amount.pdf", dest)
    db.insert_run(id="llmfail", filename="x.pdf", file_path=str(dest), sha256="llmfail", state="queued",
                  created_at=pipeline.now(), stages=pipeline.new_stages())
    pipeline.process("llmfail")
    run = db.get_run("llmfail")
    assert run["extracted"]["method"] == "rules" and run["extracted"]["total"] == 12180.0
    assert any("not reachable" in n for n in run["extracted"]["notes"])
