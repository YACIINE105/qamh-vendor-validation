"""Deterministic normalization and field validation rules (R1-R7)."""

from __future__ import annotations

import difflib
import re
from typing import Any, Optional

ARABIC_INDIC_TRANS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

REQUIRED_FIELDS: list[str] = [
    "legal_name",
    "tax_id",
    "cr_number",
    "cr_office",
    "category",
    "city",
    "governorate",
    "contact_name",
    "contact_mobile",
    "contact_email",
    "bank_name",
    "iban",
]

BANK_CODES: dict[str, str] = {
    "0011": "Delta Commercial Bank",
    "0023": "Nile Capital Bank",
    "0037": "Cairo Trade Bank",
    "0042": "Suez Union Bank",
    "0056": "Alexandria Gulf Bank",
    "0068": "Misr Heritage Bank",
}

VALID_CR_OFFICES: list[str] = [
    "Cairo",
    "Giza",
    "Alexandria",
    "10th of Ramadan",
    "6th of October",
    "Obour",
    "Sadat City",
    "Badr City",
    "Mansoura",
    "Tanta",
    "Zagazig",
    "Ismailia",
    "Port Said",
    "Suez",
    "Damietta",
    "Fayoum",
    "Beni Suef",
    "Minya",
    "Assiut",
    "Sohag",
    "Kafr El Sheikh",
]
_VALID_CR_OFFICES_LOWER: set[str] = {o.lower() for o in VALID_CR_OFFICES}

FREE_EMAIL_DOMAINS: set[str] = {
    "gmail.com",
    "yahoo.com",
    "hotmail.com",
    "outlook.com",
}

_NAME_STOPWORDS: set[str] = {
    "sae",
    "llc",
    "co",
    "company",
    "trading",
    "for",
    "el",
    "al",
    "and",
}


def to_ascii_digits(value: str) -> str:
    """Translate Arabic-Indic digits to ASCII digits."""
    return value.translate(ARABIC_INDIC_TRANS)


def normalize_tax_id(value: Optional[str]) -> Optional[str]:
    """Normalize a tax ID by converting Arabic-Indic digits and removing spaces/dashes."""
    if value is None:
        return None
    cleaned = re.sub(r"[\s\-]+", "", to_ascii_digits(str(value).strip()))
    return cleaned or None


def normalize_cr_number(value: Optional[str]) -> Optional[str]:
    """Normalize a commercial register number by converting digits and removing spaces."""
    if value is None:
        return None
    cleaned = re.sub(r"\s+", "", to_ascii_digits(str(value).strip()))
    return cleaned or None


def normalize_iban(value: Optional[str]) -> Optional[str]:
    """Normalize an IBAN by stripping spaces and upper-casing."""
    if value is None:
        return None
    cleaned = re.sub(r"\s+", "", to_ascii_digits(str(value).strip())).upper()
    return cleaned or None


def normalize_mobile(value: Optional[str]) -> Optional[str]:
    """Normalize valid Egyptian mobile numbers to +20 followed by 10 digits."""
    if value is None:
        return None
    cleaned = re.sub(r"[\s\-]+", "", to_ascii_digits(str(value).strip()))
    if not cleaned:
        return None
    if re.fullmatch(r"01[0125]\d{8}", cleaned):
        return "+20" + cleaned[1:]
    if re.fullmatch(r"\+201[0125]\d{8}", cleaned):
        return cleaned
    if re.fullmatch(r"00201[0125]\d{8}", cleaned):
        return "+20" + cleaned[4:]
    return cleaned


def is_valid_mobile_normalized(value: Optional[str]) -> bool:
    """Return True iff value normalizes to a valid +201[0125]XXXXXXXX mobile."""
    norm = normalize_mobile(value)
    return bool(norm and re.fullmatch(r"\+201[0125]\d{8}", norm))


def normalize_company_name(value: Optional[str]) -> str:
    """Normalize company name per validation_rules.md section 3.4."""
    if not value:
        return ""
    text = value.lower()
    for multi in ("s.a.e.", "s.a.e", "co."):
        text = text.replace(multi, " ")
    text = text.replace("&", " ")
    text = re.sub(r"[-.,/()\[\]{}'\"!?:;]+", " ", text)
    words = [w for w in text.split() if w not in _NAME_STOPWORDS]
    return " ".join(words)


def names_match(name_a: Optional[str], name_b: Optional[str], threshold: float = 0.90) -> bool:
    """Compare two company names using section 3.4 normalization and SequenceMatcher."""
    na = normalize_company_name(name_a)
    nb = normalize_company_name(name_b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    return difflib.SequenceMatcher(None, na, nb).ratio() >= threshold


def validate_required_fields(supplier: dict[str, Any]) -> list[str]:
    """R1: Every required field in section 1 must have a non-empty value."""
    reasons: list[str] = []
    for field in REQUIRED_FIELDS:
        val = supplier.get(field)
        if val is None or (isinstance(val, str) and not val.strip()):
            reasons.append(f"MISSING_FIELD:{field}")
    return reasons


def validate_tax_id(tax_id: Optional[str]) -> list[str]:
    """R2: Tax ID is 9 ASCII digits after removing spaces/dashes and converting digits."""
    norm = normalize_tax_id(tax_id)
    if not norm:
        return []
    if not (len(norm) == 9 and norm.isdigit()):
        return ["TAX_ID_INVALID"]
    return []


def validate_cr(cr_number: Optional[str], cr_office: Optional[str]) -> list[str]:
    """R3: CR number is 4-6 digits (no spaces) and cr_office is in section 3.2."""
    reasons: list[str] = []
    if cr_number is not None and str(cr_number).strip():
        num = normalize_cr_number(cr_number)
        if not (num and num.isdigit() and 4 <= len(num) <= 6):
            reasons.append("CR_INVALID")
    if cr_office is not None and str(cr_office).strip():
        office = str(cr_office).strip().lower()
        if office not in _VALID_CR_OFFICES_LOWER:
            if "CR_INVALID" not in reasons:
                reasons.append("CR_INVALID")
    return reasons


def validate_iban(iban: Optional[str]) -> list[str]:
    """R4: Egyptian IBAN (29 chars: EG + 27 digits) passing mod-97 check."""
    norm = normalize_iban(iban)
    if not norm:
        return []
    if not re.fullmatch(r"EG\d{27}", norm):
        return ["IBAN_INVALID"]
    rearranged = norm[4:] + norm[:4]
    numeric_str = rearranged.replace("E", "14").replace("G", "16")
    if not numeric_str.isdigit():
        return ["IBAN_INVALID"]
    if int(numeric_str) % 97 != 1:
        return ["IBAN_INVALID"]
    return []


def validate_bank_name(bank_name: Optional[str], iban: Optional[str]) -> list[str]:
    """R5: Bank code inside a valid IBAN matches bank_name per section 3.1."""
    if not iban or not bank_name or not str(bank_name).strip():
        return []
    if validate_iban(iban):
        return []
    norm = normalize_iban(iban)
    assert norm is not None
    code = norm[4:8]
    expected = BANK_CODES.get(code)
    if expected is None or bank_name.strip().lower() != expected.lower():
        return ["BANK_NAME_MISMATCH"]
    return []


def validate_mobile(mobile: Optional[str]) -> list[str]:
    """R6a: Egyptian mobile number (010/011/012/015, optional +20 or 0020)."""
    if mobile is None or not str(mobile).strip():
        return []
    if not is_valid_mobile_normalized(mobile):
        return ["MOBILE_INVALID"]
    return []


def validate_email(email: Optional[str]) -> tuple[list[str], list[str]]:
    """R6b & R6c: Valid email syntax (reject) and free mailbox check (warning)."""
    if email is None or not str(email).strip():
        return [], []
    cleaned = str(email).strip()
    if any(ch.isspace() for ch in cleaned) or cleaned.count("@") != 1:
        return ["EMAIL_INVALID"], []
    local, domain = cleaned.split("@", 1)
    if not local or not domain or "." not in domain:
        return ["EMAIL_INVALID"], []
    domain_parts = domain.split(".")
    if any(not p for p in domain_parts):
        return ["EMAIL_INVALID"], []
    warnings: list[str] = []
    if domain.lower() in FREE_EMAIL_DOMAINS:
        warnings.append("FREE_EMAIL_DOMAIN")
    return [], warnings


def validate_category(category: Optional[str]) -> list[str]:
    """R7: Category must be raw_materials or packaging."""
    if category is None or not str(category).strip():
        return []
    if category.strip().lower() not in {"raw_materials", "packaging"}:
        return ["OUT_OF_SCOPE_CATEGORY"]
    return []


def run_field_validations(supplier: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Run all R1-R7 checks and return (reject_reasons, warnings)."""
    reasons: list[str] = []
    warnings: list[str] = []

    reasons.extend(validate_required_fields(supplier))
    reasons.extend(validate_tax_id(supplier.get("tax_id")))
    reasons.extend(validate_cr(supplier.get("cr_number"), supplier.get("cr_office")))

    iban_errs = validate_iban(supplier.get("iban"))
    reasons.extend(iban_errs)
    if not iban_errs:
        reasons.extend(validate_bank_name(supplier.get("bank_name"), supplier.get("iban")))

    reasons.extend(validate_mobile(supplier.get("contact_mobile")))
    email_errs, email_warns = validate_email(supplier.get("contact_email"))
    reasons.extend(email_errs)
    warnings.extend(email_warns)
    reasons.extend(validate_category(supplier.get("category")))

    return reasons, warnings
