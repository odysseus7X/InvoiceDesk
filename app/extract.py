"""Rule-based field extraction. Works with no API key, so the demo cannot depend on network access."""
import re
from datetime import date, datetime

AMT = r"(?<![\w.,])(?:\d{1,3}(?:[,.]\d{3})+(?:[.,]\d{2})?|\d+(?:[.,]\d{2})?)(?![\d.,]*\s*%)(?!\w)"
_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}

TOTAL_LABELS = ["grand total", "total due", "amount due", "amount payable", "balance due", "invoice total",
                "total amount", "total payable", "total incl", "total"]
SUBTOTAL_LABELS = ["subtotal", "sub-total", "sub total", "net amount", "net total", "total net", "total excl",
                   "amount before tax"]
TAX_RE = re.compile(r"\b(?:sales tax|vat|gst|tax)\b(?!\s*(?:id|no|number|reg|invoice|#))", re.I)
INCLUSIVE_RE = re.compile(
    r"(?:incl(?:uding|usive|udes?|\.)?\s*(?:of\s+)?(?:all\s+)?(?:vat|tax|gst))|(?:prices?\s+includes?\s+(?:vat|tax|gst))|(?:(?:vat|tax|gst)\s+included)",
    re.I)
RATE_RE = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*%")
INVOICE_NO_RE = re.compile(
    r"\b(?:invoice|inv|bill)\b\.?[ \t]*(?:no\b\.?|number\b|num\b|#|id\b|ref\b\.?)?[ \t]*[:#.]?[ \t]*([A-Za-z0-9][A-Za-z0-9\-/]*)",
    re.I)
PO_RE = re.compile(
    r"(?:\bp\.?[ \t]?[o0]\b\.?|\bpurchase[ \t]+order\b|\byour[ \t]+order\b|\bcustomer[ \t]+order\b)[ \t]*"
    r"(?:no\b\.?|number\b|num\b|#|ref\b\.?)?[ \t]*[:#.\-]?[ \t]*([A-Za-z0-9\-]*\d[A-Za-z0-9\-]*)",
    re.I)
TITLE_WORDS_RE = re.compile(r"\b(?:tax\s+invoice|invoice|bill|statement|remit to|from:?)\b", re.I)
COMPANY_RE = re.compile(r"\b(?:inc|llc|ltd|limited|corp|corporation|co|company|gmbh|plc)\b\.?", re.I)
CURRENCY_SYMBOLS = {"$": "USD", "£": "GBP", "€": "EUR"}


def parse_amount(raw: str) -> float | None:
    s = re.sub(r"[^\d.,]", "", raw or "")
    if not s:
        return None
    last = max(s.rfind(","), s.rfind("."))
    # A final separator with two digits after it is the decimal point (1,234.50 or 1.234,50).
    if last != -1 and len(s) - last - 1 == 2:
        return float(re.sub(r"[.,]", "", s[:last]) + "." + s[last + 1:])
    return float(re.sub(r"[.,]", "", s))


def parse_date(raw: str, day_first: bool = False) -> tuple[str | None, bool]:
    """Returns (ISO date, ambiguous). Ambiguous means 03/04/2026 style, where day and month could swap."""
    raw = (raw or "").strip()
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", raw)
    if m:
        return _iso(int(m[1]), int(m[2]), int(m[3])), False
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?[ \-]+([A-Za-z]{3,9})\.?,?[ \-]+(\d{4})\b", raw)
    if m and m[2][:3].lower() in _MONTHS:
        return _iso(int(m[3]), _MONTHS[m[2][:3].lower()], int(m[1])), False
    m = re.search(r"\b([A-Za-z]{3,9})\.?[ ]+(\d{1,2})(?:st|nd|rd|th)?,?[ ]+(\d{4})\b", raw)
    if m and m[1][:3].lower() in _MONTHS:
        return _iso(int(m[3]), _MONTHS[m[1][:3].lower()], int(m[2])), False
    m = re.search(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b", raw)
    if m:
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        if a > 12:
            return _iso(y, b, a), False
        if b > 12:
            return _iso(y, a, b), False
        return (_iso(y, b, a) if day_first else _iso(y, a, b)), a != b
    return None, False


def _iso(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _amounts(text: str) -> list:
    return [parse_amount(m.group()) for m in re.finditer(AMT, text)]


def _labelled_amount(lines: list, labels: list, exclude: tuple = ()) -> tuple:
    for label in labels:
        pattern = re.compile(rf"(?<![a-z-]){re.escape(label)}", re.I)
        # From the bottom up: the real total sits below any table with a "Total" column.
        for i, line in reversed(list(enumerate(lines))):
            m = pattern.search(line)
            if not m or any(x in line.lower() for x in exclude):
                continue
            found = _amounts(line[m.end():])
            if not found and i + 1 < len(lines):
                found = _amounts(lines[i + 1])
            if found:
                return found[-1], line.strip()
    return None, None


def _find_currency(text: str) -> str | None:
    m = re.search(r"\b(USD|GBP|EUR)\b", text)
    if m:
        return m[1]
    counts = {code: text.count(sym) for sym, code in CURRENCY_SYMBOLS.items()}
    best = max(counts, key=counts.get)
    return best if counts[best] else None


def _number_from_table(lines: list) -> tuple:
    """Handles a header row like 'Invoice Number | Invoice Date | PO' with the values on the row below."""
    label = re.compile(r"\b(?:invoice|inv)\b\.?\s*(?:no\b\.?|number\b|num\b|#)", re.I)
    for i, line in enumerate(lines[:-1]):
        if label.search(line):
            for token in lines[i + 1].split():
                if any(c.isdigit() for c in token) and not PO_RE.fullmatch(token) and not parse_date(token)[0]:
                    return token.rstrip("-/.,").upper(), lines[i + 1].strip()
    return None, None


def _vendor_name(lines: list, buyer: str) -> tuple:
    buyer_key = (buyer or "").lower().split(" inc")[0]
    candidates = []
    for line in lines[:12]:
        clean = re.sub(r"\s{2,}", " ", TITLE_WORDS_RE.sub(" ", line)).strip(" :-|")
        if len(clean) < 3 or buyer_key and buyer_key in clean.lower() or re.search(r"bill(ed)?\s+to", line, re.I):
            continue
        if re.match(r"^[\d\W]", clean) or "@" in clean:
            continue
        candidates.append(clean)
    for clean in candidates:
        m = COMPANY_RE.search(clean)
        if m:
            return clean[:m.end()].strip(), clean
    return (candidates[0], candidates[0]) if candidates else (None, None)


def _dates(lines: list, day_first: bool) -> dict:
    result = {"invoice_date": None, "due_date": None, "date_ambiguous": False, "date_evidence": None}
    for line in lines:
        low = line.lower()
        if re.search(r"\b(due date|payment due|due on|due by|pay by)\b", low):
            result["due_date"] = result["due_date"] or parse_date(line, day_first)[0]
    for label in ["invoice date", "date of issue", "issue date", "date issued", "billing date", "dated", "date"]:
        for i, line in enumerate(lines):
            low = line.lower()
            if label in low and not re.search(r"\b(due|delivery|ship|service|po |order)\b[^:]*date|\bdue\b", low):
                value, ambiguous = parse_date(line[low.index(label) + len(label):], day_first)
                if not value and i + 1 < len(lines):  # Value may sit on the row below a table header.
                    value, ambiguous = parse_date(lines[i + 1], day_first)
                if value:
                    result.update(invoice_date=value, date_ambiguous=ambiguous, date_evidence=line.strip())
                    return result
    return result


def _line_items(lines: list) -> list:
    pattern = re.compile(rf"^(.*?\S)\s+(\d+(?:\.\d+)?)\s+[$£€]?({AMT})\s+[$£€]?({AMT})\s*$")
    items = []
    for line in lines:
        m = pattern.match(line.strip())
        if not m or re.search(r"\b(total|subtotal|tax|vat|balance)\b", m[1], re.I):
            continue
        qty, unit, amount = float(m[2]), parse_amount(m[3]), parse_amount(m[4])
        # Keep a row only if it multiplies out. This stops an address or date line being read as an item.
        if abs(qty * unit - amount) <= max(0.02, amount * 0.01):
            items.append({"description": m[1], "qty": qty, "unit_price": unit, "amount": amount})
    return items


def extract(text: str, buyer: str = "", base_confidence: float = 0.95) -> dict:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    currency = _find_currency(text)
    day_first = currency in ("GBP", "EUR")
    fields, conf, evidence = {}, {}, {}

    def put(name, value, source=None, confidence=base_confidence):
        fields[name] = value
        conf[name] = confidence if value is not None else 0.0
        if source and value is not None:
            evidence[name] = source

    vendor, source = _vendor_name(lines, buyer)
    put("vendor_name", vendor, source, base_confidence * 0.9)

    number = source = None
    for line in lines:
        for m in INVOICE_NO_RE.finditer(line):
            if any(c.isdigit() for c in m[1]) and not parse_date(m[1])[0]:
                number, source = m[1].rstrip("-/.").upper(), line.strip()
                break
        if number:
            break
    if not number:
        number, source = _number_from_table(lines)
    put("invoice_number", number, source)

    d = _dates(lines, day_first)
    put("invoice_date", d["invoice_date"], d["date_evidence"],
        base_confidence * (0.8 if d["date_ambiguous"] else 1))
    put("due_date", d["due_date"])

    po_raw = source = None
    for line in lines:
        m = PO_RE.search(line)
        if m and not re.search(r"p\.?\s*o\.?\s*box", line, re.I):
            digits = re.sub(r"\D", "", m[1])
            if digits:
                po_raw, source = f"PO-{digits}", line.strip()
                break
    put("po_number", po_raw, source)
    put("currency", currency)

    subtotal, source = _labelled_amount(lines, SUBTOTAL_LABELS)
    put("subtotal", subtotal, source)
    total, source = _labelled_amount(lines, TOTAL_LABELS, exclude=("subtotal", "sub-total", "sub total", "total net", "total excl", "line total", "total items"))
    put("total", total, source)

    inclusive_match = INCLUSIVE_RE.search(text)
    tax_inclusive = bool(inclusive_match)
    tax_amount = tax_rate = None
    for line in lines:
        m = TAX_RE.search(line)
        if not m:
            continue
        rate = RATE_RE.search(line)
        if rate and tax_rate is None:
            tax_rate = float(rate[1])
        found = _amounts(line[m.end():])
        if found and tax_amount is None and not re.search(r"\b(total|subtotal)\b", line[:m.start()], re.I):
            tax_amount = found[-1]
            evidence["tax_amount"] = line.strip()
    if tax_rate is None and inclusive_match:
        rate = RATE_RE.search(text[inclusive_match.start():inclusive_match.end() + 30])
        tax_rate = float(rate[1]) if rate else None
    put("tax_amount", tax_amount, evidence.get("tax_amount"))
    put("tax_rate", tax_rate)
    fields["tax_inclusive"] = tax_inclusive
    if inclusive_match:
        evidence["tax_inclusive"] = inclusive_match.group()

    bank = re.search(r"\b(?:account|acct|a/c)\b\.?\s*(?:no\b\.?|number\b|#)?\s*[:#]?\s*([A-Z0-9][A-Z0-9 \-]{5,})", text, re.I)
    routing = re.search(r"\b(?:routing|aba|sort\s*code)\b\.?\s*(?:no\b\.?|number\b|#)?\s*[:#]?\s*([0-9][0-9 \-]{4,})", text, re.I)
    iban = re.search(r"\bIBAN\b\s*[:#]?\s*([A-Z]{2}\d{2}[A-Z0-9 ]{8,30})", text, re.I)
    account = iban[1] if iban else bank[1] if bank else None
    put("bank_account", re.sub(r"[\s\-]", "", account).upper() if account else None)
    put("bank_routing", re.sub(r"\s", "", routing[1]) if routing else None)
    if account:
        evidence["bank_account"] = (iban or bank).group().strip()

    fields["line_items"] = _line_items(lines)

    low = text.lower()
    if re.search(r"\bcredit\s+(note|memo)\b", low):
        doc_type = "credit_note"
    elif re.search(r"\bstatement\s+of\s+account\b|\baccount\s+statement\b", low):
        doc_type = "statement"
    elif re.search(r"\b(pro[\s-]?forma|quotation)\b", low):
        doc_type = "proforma"
    elif re.search(r"\binvoice\b|\binv\b|\bbill\b", low):
        doc_type = "invoice"
    else:
        doc_type = "unknown"
    fields["document_type"] = doc_type
    fields["confidence"] = conf
    fields["evidence"] = evidence
    fields["method"] = "rules"
    fields["notes"] = []
    return fields


def today() -> date:
    return datetime.now().date()
