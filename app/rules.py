"""The decision logic. Plain functions: same input, same decision, and every outcome has a reason.

A check ends as pass, note, review, reject or skipped. The worst outcome sets the decision.
No check stops the others, so a reviewer sees every problem at once.
"""
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from difflib import SequenceMatcher

from .refdata import RefData, norm_name

AP, PROCUREMENT, TREASURY = "AP team", "Procurement", "Treasury"
_OWNER_RANK = [TREASURY, PROCUREMENT, AP]
KEY_FIELDS = {"invoice_number": "invoice number", "total": "total", "po_number": "PO number", "invoice_date": "invoice date"}
_STOP = {"and", "the", "for", "of", "to", "a", "in", "x", "with"}


@dataclass
class Check:
    id: str
    title: str
    outcome: str
    message: str
    owner: str | None = None
    vendor_ask: str | None = None
    evidence: dict = field(default_factory=dict)


def money(value, currency="USD") -> str:
    if value is None:
        return "unknown"
    symbol = {"USD": "$", "GBP": "£", "EUR": "€"}.get(currency, f"{currency} ")
    return f"{symbol}{value:,.2f}"


def norm_invoice_number(number: str) -> str:
    """INV-00882, inv 882 and #882 are all the same invoice to a person, so they must match here too."""
    s = re.sub(r"[^A-Z0-9]", "", (number or "").upper())
    s = re.sub(r"^(INVOICE|INV|NO)+(?=\d)", "", s).replace("O", "0")
    return s.lstrip("0") or s


# ---------- Document checks ----------

def check_document(ex: dict, policy: dict, today: date) -> list:
    checks = []
    conf = ex.get("confidence", {})

    doc_type = ex.get("document_type")
    if doc_type != "invoice":
        names = {"credit_note": "a credit note", "statement": "a statement of account", "proforma": "a pro-forma or quote",
                 "unknown": "not clearly an invoice"}
        checks.append(Check("DOC-TYPE", "Document is an invoice", "review",
                            f"This looks like {names[doc_type]}, so it should not be paid as an invoice.", AP))
    else:
        checks.append(Check("DOC-TYPE", "Document is an invoice", "pass", "Document is an invoice."))

    missing = [label for key, label in [("invoice_number", "invoice number"), ("invoice_date", "invoice date"),
                                        ("total", "total amount"), ("vendor_name", "vendor name")] if not ex.get(key)]
    if missing:
        text = _join(missing)
        checks.append(Check("REQ-FIELDS", "Required fields present", "reject",
                            f"The invoice has no {text}. We cannot record or pay it without this, and we should not guess.",
                            AP, vendor_ask=f"The invoice you sent has no {text}. Please send a corrected invoice."))
    else:
        checks.append(Check("REQ-FIELDS", "Required fields present", "pass", "Vendor, number, date and total are all there."))

    low = [KEY_FIELDS[k] for k in KEY_FIELDS if ex.get(k) is not None and conf.get(k, 1) < policy["min_field_confidence"]]
    if low:
        checks.append(Check("READ-CONF", "Document was read reliably", "review",
                            f"Not sure we read the {_join(low)} correctly. A person should compare these with the document.", AP,
                            evidence={k: conf.get(k) for k in KEY_FIELDS}))
    else:
        checks.append(Check("READ-CONF", "Document was read reliably", "pass", "Key fields were read with good confidence."))

    checks.append(_check_arithmetic(ex, policy))
    checks.append(_check_date(ex, policy, today))
    return checks


def _check_arithmetic(ex: dict, policy: dict) -> Check:
    title, tol = "Numbers add up", policy["rounding_tolerance"]
    cur = ex.get("currency") or "USD"
    total, subtotal, tax = ex.get("total"), ex.get("subtotal"), ex.get("tax_amount")
    if total is None:
        return Check("ARITHMETIC", title, "skipped", "No total to check.")
    if total <= 0:
        return Check("ARITHMETIC", title, "review", f"Total is {money(total, cur)}. Nothing to pay.", AP)
    problems = []
    lines = ex.get("line_items") or []
    if lines:
        line_sum = round(sum(i["amount"] for i in lines), 2)
        base = total if ex.get("tax_inclusive") else subtotal
        if base is not None and abs(line_sum - base) > tol:
            problems.append(f"line items add up to {money(line_sum, cur)} but the invoice says {money(base, cur)}")
    if not ex.get("tax_inclusive") and subtotal is not None:
        expected = subtotal + (tax or 0)
        if abs(expected - total) > tol:
            problems.append(f"subtotal plus tax is {money(expected, cur)} but the total says {money(total, cur)}")
    if problems:
        return Check("ARITHMETIC", title, "review", "Numbers do not add up: " + "; ".join(problems) + ".", AP,
                     vendor_ask="The figures on your invoice do not add up. Please check them and confirm the right amount.")
    basis = "itemised lines reconcile" if lines else "invoice is bundled, so only totals could be checked"
    return Check("ARITHMETIC", title, "pass", f"Totals reconcile; {basis}.")


def _check_date(ex: dict, policy: dict, today: date) -> Check:
    title = "Invoice date makes sense"
    raw = ex.get("invoice_date")
    if not raw:
        return Check("DATE", title, "skipped", "No invoice date to check.")
    age = (today - date.fromisoformat(raw)).days
    if age < -policy["max_future_days"]:
        return Check("DATE", title, "review", f"Invoice is dated {raw}, which is in the future.", AP)
    if age > policy["max_invoice_age_days"]:
        return Check("DATE", title, "review", f"Invoice is {age} days old. Check that it was not already paid.", AP)
    return Check("DATE", title, "pass", f"Dated {raw}, {max(age, 0)} days ago.")


# ---------- Vendor and bank checks ----------

def match_vendor(name: str, ref: RefData) -> tuple:
    """Returns (vendor, how). A close but inexact name is a warning, because lookalikes are a known fraud."""
    key = norm_name(name)
    if not key:
        return None, "none"
    for vendor in ref.vendors:
        names = [vendor["name"]] + [a for a in vendor["aliases"].split("|") if a]
        if key in {norm_name(n) for n in names}:
            return vendor, "exact"
    best, score = None, 0.0
    for vendor in ref.vendors:
        ratio = SequenceMatcher(None, key, norm_name(vendor["name"])).ratio()
        if ratio > score:
            best, score = vendor, ratio
    return (best, "similar") if score >= 0.82 else (None, "none")


def check_vendor(ex: dict, ref: RefData) -> tuple:
    title = "Vendor is approved"
    name = ex.get("vendor_name")
    if not name:
        return None, [Check("VENDOR", title, "skipped", "No vendor name to check.")]
    vendor, how = match_vendor(name, ref)
    if how == "none":
        return None, [Check("VENDOR", title, "review", f"“{name}” is not on the approved vendor list.", PROCUREMENT)]
    if how == "similar":
        return None, [Check("VENDOR", title, "review",
                            f"“{name}” looks like approved vendor “{vendor['name']}” but is not the same name. "
                            "It could be a typing error or a lookalike company.", PROCUREMENT,
                            evidence={"closest": vendor["vendor_id"]})]
    if vendor["status"] != "active":
        return vendor, [Check("VENDOR", title, "reject",
                              f"{vendor['name']} is on the vendor list but its status is “{vendor['status']}”. We cannot pay it.",
                              PROCUREMENT)]
    return vendor, [Check("VENDOR", title, "pass", f"{vendor['name']} ({vendor['vendor_id']}) is active.")]


def check_bank(ex: dict, vendor: dict | None) -> list:
    title = "Bank details match our records"
    if not vendor:
        return [Check("BANK", title, "skipped", "No matched vendor to compare with.")]
    account, routing = ex.get("bank_account"), ex.get("bank_routing")
    if not account and not routing:
        return [Check("BANK", title, "pass", "No bank details on the invoice. Payment would use the details on file.")]
    clean = lambda s: re.sub(r"[\s\-]", "", s or "").upper()
    changed = []
    if account and clean(account) != clean(vendor["bank_account"]):
        changed.append(f"account …{clean(account)[-4:]} (on file: …{clean(vendor['bank_account'])[-4:]})")
    if routing and clean(routing) != clean(vendor["bank_routing"]):
        changed.append(f"routing {routing} (on file: {vendor['bank_routing']})")
    if changed:
        return [Check("BANK", title, "review",
                      f"Bank details differ from our records: {'; '.join(changed)}. Changed bank details on a normal-looking "
                      "invoice are a common payment fraud. Do not pay until confirmed.", TREASURY,
                      evidence={"callback_phone": vendor["contact_phone"]})]
    return [Check("BANK", title, "pass", "Bank details on the invoice match our records.")]


# ---------- Duplicate check ----------

def check_duplicates(ex: dict, vendor: dict | None, sha256: str, ledger: list, policy: dict) -> list:
    title = "Not already received"
    cur = ex.get("currency") or "USD"
    live = [row for row in ledger if row["state"] != "rejected"]
    same_file = next((r for r in live if r.get("sha256") == sha256), None)
    if same_file:
        return [Check("DUPLICATE", title, "reject",
                      f"This exact file was already received as invoice {same_file['invoice_number'] or '(no number)'}.", AP,
                      vendor_ask="We already have this invoice, so we have not processed it again.",
                      evidence={"matched": same_file["invoice_number"]})]
    number, total = ex.get("invoice_number"), ex.get("total")
    vendor_key = _vendor_key(ex, vendor)
    mine = [r for r in live if r["vendor_key"] == vendor_key]
    norm = norm_invoice_number(number)
    if norm:
        hit = next((r for r in mine if norm_invoice_number(r["invoice_number"]) == norm), None)
        if hit:
            return [Check("DUPLICATE", title, "reject",
                          f"Invoice {number} is the same as {hit['invoice_number']} (dated {hit['invoice_date']}), "
                          "already on record from this vendor.", AP,
                          vendor_ask=f"We already have invoice {hit['invoice_number']}, so we have not processed it again.",
                          evidence={"matched": hit["invoice_number"]})]
    if total is not None:
        for r in mine:
            if r["total"] is None or abs(r["total"] - total) > 0.005:
                continue
            old_norm = norm_invoice_number(r["invoice_number"])
            reasons = []
            if norm and old_norm and (norm.startswith(old_norm) or old_norm.startswith(norm)):
                reasons.append(f"its number {number} is {r['invoice_number']} with something added")
            if ex.get("invoice_date") and r["invoice_date"]:
                days = abs((date.fromisoformat(ex["invoice_date"]) - date.fromisoformat(r["invoice_date"])).days)
                if days <= policy["duplicate_window_days"]:
                    reasons.append(f"it is dated {days} days from that invoice")
            if reasons:
                return [Check("DUPLICATE", title, "review",
                              f"Possible duplicate of {r['invoice_number']} ({money(r['total'], cur)}, {r['invoice_date']}): "
                              f"same vendor, same amount, and {', and '.join(reasons)}. It could be a re-issue, so a person "
                              "should decide. Paying it would pay this amount twice.", AP,
                              vendor_ask=f"Is invoice {number} a replacement for {r['invoice_number']}, or a new charge? "
                                         "Please confirm.",
                              evidence={"matched": r["invoice_number"]})]
    return [Check("DUPLICATE", title, "pass", "No matching invoice on record. Repeat amounts far apart in time are allowed.")]


def _vendor_key(ex: dict, vendor: dict | None) -> str:
    return vendor["vendor_id"] if vendor else norm_name(ex.get("vendor_name") or "")


# ---------- PO match ----------

def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z]{3,}", (text or "").lower()) if w not in _STOP}


def suggest_po(ex: dict, vendor: dict, ref: RefData) -> list:
    """Scores this vendor's open POs by amount (70%) and description (30%), best first."""
    total = ex.get("total")
    if total is None:
        return []
    invoice_words = _words(" ".join(i["description"] for i in ex.get("line_items") or []))
    scored = []
    for po in ref.pos:
        if po["vendor_id"] != vendor["vendor_id"] or po["status"] != "open":
            continue
        net, _ = net_for_po(ex, po)
        amount_score = max(0.0, 1 - abs(net - po["net_amount"]) / po["net_amount"])
        po_words = _words(po["description"])
        words_score = len(invoice_words & po_words) / len(po_words) if po_words else 0
        # A bundled invoice has no item text to compare, so only the amount can count.
        score = 0.7 * amount_score + 0.3 * min(1.0, words_score * 2) if invoice_words else 0.9 * amount_score
        scored.append({"po": po, "score": round(score, 3)})
    return sorted(scored, key=lambda c: -c["score"])


def net_for_po(ex: dict, po: dict) -> tuple:
    """POs hold amounts before tax, so we compare before-tax amounts. Tax can be shown in many ways."""
    total, subtotal, tax, rate = ex.get("total"), ex.get("subtotal"), ex.get("tax_amount"), ex.get("tax_rate")
    cur = ex.get("currency") or po["currency"]
    if ex.get("tax_inclusive"):
        if tax is not None:
            return round(total - tax, 2), f"Tax is inside the total: {money(total, cur)} less tax {money(tax, cur)}."
        used = rate if rate is not None else po["tax_rate_pct"]
        source = "printed on the invoice" if rate is not None else "from the PO, because the invoice shows none"
        return round(total / (1 + used / 100), 2), f"Tax is inside the total: {money(total, cur)} ÷ {1 + used / 100:g}, with {used:g}% {source}."
    if subtotal is not None:
        return subtotal, "Tax is shown separately, so the subtotal was used."
    if tax is not None:
        return round(total - tax, 2), "Before-tax amount is total less the tax shown."
    gross = po["net_amount"] * (1 + po["tax_rate_pct"] / 100)
    if po["tax_rate_pct"] and abs(total - gross) < abs(total - po["net_amount"]):
        return round(total / (1 + po["tax_rate_pct"] / 100), 2), (
            f"Invoice shows no tax line, but its total is closest to the PO amount with {po['tax_rate_pct']:g}% tax, so tax was assumed to be included.")
    return total, "Invoice shows no tax, so the total was compared with the PO amount."


def check_po(ex: dict, vendor: dict | None, ref: RefData, ledger: list) -> tuple:
    """Returns (po_view, checks)."""
    policy, title = ref.policy, "Matches a purchase order"
    raw = ex.get("po_number")
    po, source, checks = (ref.po(raw) if raw else None), "explicit", []

    if not po:
        prefix = f"PO {raw} on the invoice is not in our system. " if raw else "Invoice does not quote a PO. "
        if not vendor or ex.get("total") is None:
            return None, [Check("PO-FOUND", title, "review", prefix + "We could not suggest one without a known vendor and total.",
                                PROCUREMENT, vendor_ask="Please send the purchase order number for this invoice.")]
        candidates = suggest_po(ex, vendor, ref)
        strong = [c for c in candidates if c["score"] >= policy["implied_po_min_score"]]
        if not strong:
            return None, [Check("PO-FOUND", title, "review", prefix + f"No open PO from {vendor['name']} is a close match.",
                                PROCUREMENT, vendor_ask="Please send the purchase order number for this invoice.")]
        if len(strong) > 1 and strong[0]["score"] - strong[1]["score"] < policy["implied_po_ambiguity_margin"]:
            names = " and ".join(c["po"]["po_number"] for c in strong[:2])
            return None, [Check("PO-FOUND", title, "review", prefix + f"{names} fit equally well, so we did not pick one.",
                                PROCUREMENT, vendor_ask="Please send the purchase order number for this invoice.")]
        po, source = strong[0]["po"], "suggested"
        checks.append(Check("PO-FOUND", title, "review",
                            prefix + f"Best match is {po['po_number']} ({po['description']}), {strong[0]['score']:.0%} fit. "
                            "A guessed PO is never approved without a person, even when the numbers fit.", PROCUREMENT,
                            vendor_ask="Please quote the purchase order number on your invoices.",
                            evidence={"suggested_po": po["po_number"], "score": strong[0]["score"]}))
    else:
        checks.append(Check("PO-FOUND", title, "pass", f"Invoice quotes {po['po_number']}, found in the PO list."))
        if vendor and po["vendor_id"] != vendor["vendor_id"]:
            owner = ref.vendor_by_id(po["vendor_id"])
            checks.append(Check("PO-VENDOR", "PO belongs to this vendor", "review",
                                f"{po['po_number']} was raised for {owner['name'] if owner else po['vendor_id']}, not for this vendor.",
                                PROCUREMENT))
        if po["status"] != "open":
            checks.append(Check("PO-OPEN", "PO is open", "review", f"{po['po_number']} is {po['status']}, so it should not take new charges.", PROCUREMENT))

    cur = ex.get("currency") or po["currency"]
    if ex.get("currency") and ex["currency"] != po["currency"]:
        checks.append(Check("CURRENCY", "Currency matches PO", "review",
                            f"Invoice is in {ex['currency']} but {po['po_number']} is in {po['currency']}. Amounts cannot be compared directly.",
                            PROCUREMENT, vendor_ask=f"Your invoice is in {ex['currency']} but our order is in {po['currency']}. Please confirm the billing currency."))
        return _po_view(po, source, None, ledger, policy), checks
    if ex.get("total") is None:
        return _po_view(po, source, None, ledger, policy), checks

    net, how = net_for_po(ex, po)
    checks.extend(_check_tax(ex, po, net, policy))
    view = _po_view(po, source, net, ledger, policy, tax_note=how)
    checks.append(_check_amount(view, cur))
    if ex["total"] >= policy["auto_approve_limit"]:
        checks.append(Check("LIMIT", "Under automatic approval limit", "review",
                            f"{money(ex['total'], cur)} is at or above the {money(policy['auto_approve_limit'], cur)} limit for automatic approval.", AP))
    return view, checks


def _po_view(po: dict, source: str, net: float | None, ledger: list, policy: dict, tax_note: str | None = None) -> dict:
    key = po["po_number"]
    billed = round(sum(r["net"] or 0 for r in ledger if r["po_number"] == key and r["state"] == "approved"), 2)
    pending = round(sum(r["net"] or 0 for r in ledger if r["po_number"] == key and r["state"] == "pending"), 2)
    tolerance = round(min(po["net_amount"] * policy["tolerance_pct"] / 100, policy["tolerance_abs"]), 2)
    return {"po_number": key, "source": source, "description": po["description"], "currency": po["currency"],
            "po_net": po["net_amount"], "billed": billed, "pending": pending, "this_invoice": net,
            "tolerance": tolerance, "tax_note": tax_note, "buyer_owner": po["buyer_owner"]}


def _check_amount(v: dict, cur: str) -> Check:
    title = "Amount fits the PO"
    po_net, billed, pending, net, tolerance = v["po_net"], v["billed"], v["pending"], v["this_invoice"], v["tolerance"]
    po = v["po_number"]
    after = round(billed + net, 2)
    over = round(after - po_net, 2)
    if over > tolerance:
        earlier = f"{money(billed, cur)} already billed plus this " if billed else "This "
        return Check("AMOUNT", title, "review",
                     f"{earlier}{money(net, cur)} comes to {money(after, cur)} on a {money(po_net, cur)} PO: "
                     f"{money(over, cur)} over, and the limit is {money(tolerance, cur)}.", PROCUREMENT,
                     vendor_ask=f"This invoice takes {po} {money(over, cur)} over its approved amount. Please send supporting detail for the extra charge.",
                     evidence={"over_by": over})
    if pending and after + pending - po_net > tolerance:
        return Check("AMOUNT", title, "review",
                     f"This invoice fits on its own, but {money(pending, cur)} from other held invoices on {po} would take the PO over its amount if all were approved.",
                     PROCUREMENT)
    if over > 0.005:
        return Check("AMOUNT", title, "note",
                     f"{money(over, cur)} over {po} ({over / po_net:.1%}), inside the {money(tolerance, cur)} limit. Accepted and recorded.")
    left = round(po_net - after, 2)
    if left > 0.005:
        return Check("AMOUNT", title, "pass", f"Part billing: {money(after, cur)} of {money(po_net, cur)} now billed, {money(left, cur)} left on {po}.")
    return Check("AMOUNT", title, "pass", f"Matches {po} exactly at {money(net, cur)}.")


def _check_tax(ex: dict, po: dict, net: float, policy: dict) -> list:
    title = "Tax rate matches PO"
    tax = ex.get("tax_amount")
    rate = ex.get("tax_rate")
    if rate is None and tax is not None and net:
        rate = round(tax / net * 100, 2)
    if rate is None:
        return []
    if abs(rate - po["tax_rate_pct"]) > policy["tax_rate_tolerance_pts"]:
        return [Check("TAX", title, "review", f"Invoice charges {rate:g}% tax, but {po['po_number']} expects {po['tax_rate_pct']:g}%.", AP,
                      vendor_ask=f"Your invoice charges {rate:g}% tax. We expected {po['tax_rate_pct']:g}%. Please confirm.")]
    return [Check("TAX", title, "pass", f"{rate:g}% tax matches the PO.")]


# ---------- Decision ----------

def decide(checks: list, ex: dict, vendor: dict | None, po_view: dict | None) -> dict:
    cur = ex.get("currency") or "USD"
    rejects = [c for c in checks if c.outcome == "reject"]
    reviews = [c for c in checks if c.outcome == "review"]
    notes = [c for c in checks if c.outcome == "note"]
    label = f"Invoice {ex.get('invoice_number') or '(no number)'} from {(vendor or {}).get('name') or ex.get('vendor_name') or 'unknown vendor'} for {money(ex.get('total'), cur)}"
    bad = rejects or reviews
    owner = next((o for o in _OWNER_RANK if any(c.owner == o for c in bad)), None)
    passed = sum(c.outcome in ("pass", "note") for c in checks)
    bank_flag = any(c.id == "BANK" and c.outcome == "review" for c in checks)

    if rejects:
        status, headline = "REJECTED", "Rejected: do not pay"
        summary = f"{label} was rejected. {rejects[0].message}"
        action = "Send the drafted reply to the vendor. No payment was set up."
    elif reviews:
        status, headline = "NEEDS_REVIEW", f"Held for {owner}"
        count = f"{len(reviews)} issues need" if len(reviews) > 1 else "1 issue needs"
        summary = f"{label} is on hold. {count} a person to decide; {passed} of {len(checks)} checks passed."
        action = f"{owner} to review the {'issues' if len(reviews) > 1 else 'issue'} above, then approve or reject."
        if bank_flag:
            phone = next(c.evidence["callback_phone"] for c in checks if c.id == "BANK")
            action = (f"Treasury to call the vendor on the number we have on file ({phone}). Do not use contact "
                      "details from the invoice, and do not reply by email: the email could be part of the fraud.")
    else:
        status, headline = "APPROVED", "Approved for payment"
        extra = " One difference was accepted within tolerance." if notes else ""
        summary = f"{label} passed all {passed} checks.{extra}"
        action = "Ready to post for payment. Recorded against the PO."

    asks = [c.vendor_ask for c in rejects + reviews if c.vendor_ask]
    email = None
    if asks and vendor is not None and not bank_flag:
        email = _draft_email(vendor, ex, asks)
    elif asks and not bank_flag:
        email = _draft_email(None, ex, asks)
    return {"status": status, "headline": headline, "summary": summary,
            "reasons": [_reason(c) for c in rejects + reviews + notes],
            "owner": owner, "next_action": action, "email": email, "po_view": po_view,
            "checks": [asdict(c) for c in checks]}


def _reason(c: Check) -> dict:
    return {"id": c.id, "title": c.title, "outcome": c.outcome, "message": c.message, "owner": c.owner}


def _draft_email(vendor: dict | None, ex: dict, asks: list) -> dict:
    number = ex.get("invoice_number")
    subject = f"Query on invoice {number}" if number else "Query on your recent invoice"
    points = "\n".join(f"- {ask}" for ask in dict.fromkeys(asks))
    return {"to": vendor["contact_email"] if vendor else "(no vendor on file)", "subject": subject,
            "body": f"Hello,\n\nWe could not complete processing of your invoice for this reason:\n\n{points}\n\n"
                    "Please reply to this email. We will continue as soon as we hear from you.\n\nAccounts Payable"}


def _join(items: list) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " or " + items[-1]
