"""Vendor master, purchase orders and policy. Stands in for the procurement system."""
import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

_SUFFIXES = {"inc", "incorporated", "llc", "ltd", "limited", "co", "corp", "corporation", "company", "gmbh", "plc"}


def norm_name(name: str) -> str:
    text = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower().replace("&", " and "))
    return " ".join(t for t in text.split() if t not in _SUFFIXES)


def po_key(value: str) -> str:
    """'PO-4488', 'P0 4488' and '4488' all point at the same PO."""
    return re.sub(r"\D", "", value or "").lstrip("0")


@dataclass
class RefData:
    vendors: list
    pos: list
    policy: dict

    def po(self, raw: str):
        key = po_key(raw)
        return next((p for p in self.pos if po_key(p["po_number"]) == key), None) if key else None

    def vendor_by_id(self, vendor_id: str):
        return next((v for v in self.vendors if v["vendor_id"] == vendor_id), None)


def _read_csv(path: Path) -> list:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def read_seed_ledger() -> list:
    return _read_csv(DATA_DIR / "invoice_ledger_seed.csv")


def load() -> RefData:
    vendors = _read_csv(DATA_DIR / "vendors.csv")
    pos = _read_csv(DATA_DIR / "purchase_orders.csv")
    for p in pos:
        p["net_amount"] = float(p["net_amount"])
        p["tax_rate_pct"] = float(p["tax_rate_pct"])
    policy = json.loads((DATA_DIR / "policy.json").read_text())
    return RefData(vendors, pos, policy)
