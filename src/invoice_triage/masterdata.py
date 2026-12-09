"""Load supplier and purchase-order master data from CSV."""
from __future__ import annotations

import csv
from pathlib import Path


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def load_suppliers(path: Path) -> tuple[dict, dict]:
    by_tax: dict = {}
    by_name: dict = {}
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            row = dict(row)
            by_tax[row["tax_id"].strip()] = row
            by_name[_norm(row["name"])] = row
    return by_tax, by_name


def load_purchase_orders(path: Path) -> dict:
    orders: dict = {}
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            row = dict(row)
            orders[row["po_number"].strip()] = row
    return orders
