"""Deterministic decision engine applying R1-R11 to extracted supplier records."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src.lookup_tool import DEFAULT_VENDOR_MASTER_PATH, search_vendor_master
from src.schema import SupplierExtraction
from src.validators import (
    normalize_iban,
    normalize_mobile,
    normalize_tax_id,
    run_field_validations,
)


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def build_normalized_supplier_dict(extraction: SupplierExtraction) -> dict[str, Any]:
    """Build output supplier dict with section 4 normalized tax_id, iban, and contact_mobile."""
    data = extraction.model_dump(exclude={"conflicts", "suspicious_instructions"})
    data["tax_id"] = normalize_tax_id(data.get("tax_id"))
    data["iban"] = normalize_iban(data.get("iban"))
    data["contact_mobile"] = normalize_mobile(data.get("contact_mobile"))
    return data


def evaluate_registration(
    registration_id: str,
    source_file: str,
    extraction: SupplierExtraction,
    approved_tax_ids: dict[str, str],
    prompt_version: str,
    model_name: str,
    vendor_master_path: Path = DEFAULT_VENDOR_MASTER_PATH,
    tool_matches: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Apply rules R1-R11 deterministically in code and return the section 4 record dict."""
    raw_supplier = extraction.model_dump(exclude={"conflicts", "suspicious_instructions"})
    reasons, warnings = run_field_validations(raw_supplier)

    # R8: unresolved conflicts from extraction
    for conflict in extraction.conflicts:
        reasons.append(f"INCONSISTENT_DATA:{conflict.field}")

    # R11: prompt injection / suspicious instructions
    if extraction.suspicious_instructions:
        warnings.append("SUSPICIOUS_INSTRUCTION")

    norm_tax = normalize_tax_id(extraction.tax_id)
    norm_iban = normalize_iban(extraction.iban)

    # Deterministic full scan against vendor_master.csv (covering legal_name & trade_name)
    vm_hits_by_id: dict[str, dict[str, Any]] = {}
    for q_name in (extraction.legal_name, extraction.trade_name):
        if q_name or norm_tax or norm_iban:
            for hit in search_vendor_master(
                tax_id=norm_tax,
                iban=norm_iban,
                name=q_name,
                csv_path=vendor_master_path,
            ):
                vid = str(hit["vendor_id"])
                if vid not in vm_hits_by_id:
                    vm_hits_by_id[vid] = hit
                else:
                    merged = set(vm_hits_by_id[vid].get("matched_by", [])) | set(hit.get("matched_by", []))
                    vm_hits_by_id[vid]["matched_by"] = sorted(merged)

    # Also inspect any tool matches returned during function calling
    for hit in tool_matches or []:
        vid = str(hit.get("vendor_id") or "")
        if vid and vid not in vm_hits_by_id:
            vm_hits_by_id[vid] = hit

    matches_out: list[dict[str, str]] = []
    for vid, hit in sorted(vm_hits_by_id.items()):
        matched_by = set(hit.get("matched_by", []))
        status = str(hit.get("status") or "").lower()
        row_tax = normalize_tax_id(hit.get("tax_id"))

        if "tax_id" in matched_by:
            if status == "active":
                reasons.append("DUPLICATE_TAX_ID")
                matches_out.append({"rule": "R9a", "vendor_id": vid, "status": status})
            elif status == "inactive":
                reasons.append("REACTIVATE_EXISTING")
                matches_out.append({"rule": "R9b", "vendor_id": vid, "status": status})
            elif status == "blocked":
                reasons.append("VENDOR_BLOCKED")
                matches_out.append({"rule": "R9c", "vendor_id": vid, "status": status})

        if "iban" in matched_by and (not norm_tax or norm_tax != row_tax):
            reasons.append("DUPLICATE_IBAN")
            matches_out.append({"rule": "R9d", "vendor_id": vid, "status": status})

        if "name" in matched_by and "tax_id" not in matched_by and (not norm_tax or norm_tax != row_tax):
            warnings.append("POSSIBLE_DUPLICATE_NAME")
            matches_out.append({"rule": "R9e", "vendor_id": vid, "status": status})

    # R10: duplicate tax ID against earlier approved registrations in this batch
    if norm_tax and norm_tax in approved_tax_ids:
        earlier_id = approved_tax_ids[norm_tax]
        reasons.append("DUPLICATE_IN_BATCH")
        matches_out.append({"rule": "R10", "registration_id": earlier_id})

    reasons = _dedupe(reasons)
    warnings = _dedupe(warnings)
    decision = "rejected" if reasons else "approved"

    if decision == "approved" and norm_tax and len(norm_tax) == 9 and norm_tax.isdigit():
        approved_tax_ids[norm_tax] = registration_id

    return {
        "registration_id": registration_id,
        "source_file": source_file,
        "decision": decision,
        "reasons": reasons,
        "warnings": warnings,
        "matches": matches_out,
        "supplier": build_normalized_supplier_dict(extraction),
        "prompt_version": prompt_version,
        "model": model_name,
        "processed_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    }
