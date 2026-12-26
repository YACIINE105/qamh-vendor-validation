"""Vendor master search tool for Gemini function calling and deterministic rule checks."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Optional

from src.validators import names_match, normalize_iban, normalize_tax_id

DEFAULT_VENDOR_MASTER_PATH = Path(__file__).resolve().parents[1] / "data" / "vendor_master.csv"


def load_vendor_master(csv_path: Path = DEFAULT_VENDOR_MASTER_PATH) -> list[dict[str, str]]:
    """Load all rows from vendor_master.csv as dicts."""
    with open(csv_path, mode="r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def search_vendor_master(
    tax_id: Optional[str] = None,
    iban: Optional[str] = None,
    name: Optional[str] = None,
    csv_path: Path = DEFAULT_VENDOR_MASTER_PATH,
) -> list[dict[str, object]]:
    """Search a vendor_master CSV file using normalized tax_id, IBAN, and company name."""
    rows = load_vendor_master(csv_path)

    norm_tax = normalize_tax_id(tax_id)
    norm_iban = normalize_iban(iban)
    query_name = (name or "").strip()

    matches: list[dict[str, object]] = []
    for row in rows:
        row_tax = normalize_tax_id(row.get("tax_id"))
        row_iban = normalize_iban(row.get("iban"))
        row_legal = (row.get("legal_name") or "").strip()
        row_trade = (row.get("trade_name") or "").strip()

        matched_by: list[str] = []
        if norm_tax and row_tax and norm_tax == row_tax:
            matched_by.append("tax_id")
        if norm_iban and row_iban and norm_iban == row_iban:
            matched_by.append("iban")
        if query_name and (
            names_match(query_name, row_legal)
            or (row_trade and names_match(query_name, row_trade))
        ):
            matched_by.append("name")

        if matched_by:
            matches.append(
                {
                    "vendor_id": row["vendor_id"],
                    "legal_name": row_legal,
                    "trade_name": row_trade or None,
                    "tax_id": row_tax,
                    "iban": row_iban,
                    "status": (row.get("status") or "").strip().lower(),
                    "matched_by": matched_by,
                }
            )
    return matches


def lookup_vendor(tax_id: str = "", iban: str = "", name: str = "") -> list[dict[str, object]]:
    """Search vendor_master.csv with normalized values and return every matching vendor.

    Args:
        tax_id: Supplier tax registration number (dashes, spaces, Arabic-Indic supported).
        iban: Supplier IBAN (spaces ignored, case-insensitive).
        name: Supplier legal or trade name.

    Returns:
        List of matching vendor dicts containing vendor_id, legal_name, status, and matched_by.
    """
    return search_vendor_master(
        tax_id=tax_id or None,
        iban=iban or None,
        name=name or None,
        csv_path=DEFAULT_VENDOR_MASTER_PATH,
    )
