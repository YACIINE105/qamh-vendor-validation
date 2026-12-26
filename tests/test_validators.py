"""Unit tests for R1-R7 validators and section 3 normalization."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.validators import (
    names_match,
    normalize_mobile,
    normalize_tax_id,
    run_field_validations,
    validate_bank_name,
    validate_category,
    validate_cr,
    validate_email,
    validate_iban,
    validate_mobile,
    validate_required_fields,
    validate_tax_id,
)


def test_iban_section_3_1_examples() -> None:
    """Section 3.1 worked IBAN examples: valid check passes, wrong check fails."""
    assert validate_iban("EG81 0011 5306 2601 8159 0830 1661 3") == []
    assert validate_iban("EG90 0011 5306 2601 8159 0830 1661 3") == ["IBAN_INVALID"]
    assert validate_iban("EG17 0011 0263 6731 7787 7811 4280 3") == []
    assert validate_iban("DE89370400440532013000") == ["IBAN_INVALID"]


def test_tax_id_normalization_and_validation() -> None:
    """R2 handles dashes, spaces, Arabic-Indic digits, and rejects non-9-digit values."""
    assert normalize_tax_id("٣٤٧-٢١٥-٦٨٩") == "347215689"
    assert validate_tax_id("٣٤٧-٢١٥-٦٨٩") == []
    assert validate_tax_id("318-402-557") == []
    assert validate_tax_id("417 362 08") == ["TAX_ID_INVALID"]
    assert validate_tax_id("771-903-5546") == ["TAX_ID_INVALID"]


def test_bank_name_matching() -> None:
    """R5 checks bank code inside a valid IBAN and skips when IBAN is invalid."""
    assert validate_bank_name("Delta Commercial Bank", "EG81 0011 5306 2601 8159 0830 1661 3") == []
    assert validate_bank_name("Alexandria Gulf Bank", "EG560037572753607618777381997") == ["BANK_NAME_MISMATCH"]
    assert validate_bank_name("Wrong Bank", "EG90 0011 5306 2601 8159 0830 1661 3") == []


def test_cr_validation() -> None:
    """R3 validates 4-6 digit CR number and allowed Section 3.2 registry office."""
    assert validate_cr("48213", "10th of Ramadan") == []
    assert validate_cr("5532", "Mansoura") == []
    assert validate_cr("45A12", "Beni Suef") == ["CR_INVALID"]
    assert validate_cr("123", "Cairo") == ["CR_INVALID"]
    assert validate_cr("12345", "Unknown Office") == ["CR_INVALID"]


def test_mobile_and_email_and_category() -> None:
    """R6a, R6b, R6c, and R7 rules accept valid Egyptian formats and flag bad inputs."""
    assert normalize_mobile("0100 482 3391") == "+201004823391"
    assert normalize_mobile("0020 122 750 4418") == "+201227504418"
    assert validate_mobile("+20 100 482 3391") == []
    assert validate_mobile("0109 552 813") == ["MOBILE_INVALID"]
    assert validate_mobile("0223456789") == ["MOBILE_INVALID"]

    assert validate_email("m.fathy@elnour-ingredients.com") == ([], [])
    assert validate_email("hassanbros.seeds@gmail.com") == ([], ["FREE_EMAIL_DOMAIN"])
    assert validate_email("bad-email") == (["EMAIL_INVALID"], [])

    assert validate_category("raw_materials") == []
    assert validate_category("packaging") == []
    assert validate_category("other") == ["OUT_OF_SCOPE_CATEGORY"]


def test_required_fields_and_name_matching() -> None:
    """R1 reports all missing required fields and section 3.4 matches fuzzy names."""
    missing = validate_required_fields({"legal_name": "Acme", "iban": None, "bank_name": ""})
    assert "MISSING_FIELD:iban" in missing
    assert "MISSING_FIELD:bank_name" in missing
    assert "MISSING_FIELD:tax_id" in missing
    assert names_match("Al Amal Plastics Industries", "Al-Amal Plastic Industries S.A.E.") is True
    assert names_match("El Nour Bakery Ingredients", "Nile Star Oils Trading LLC") is False


def test_combined_field_validation_lists_all_reasons() -> None:
    """Combined validator collects every reason rather than stopping on the first."""
    reasons, warnings = run_field_validations(
        {
            "legal_name": "Test Co.",
            "tax_id": "12345678",
            "cr_number": "45A12",
            "cr_office": "Cairo",
            "category": "other",
            "city": "Cairo",
            "governorate": "Cairo",
            "contact_name": "Ali",
            "contact_mobile": "0109552813",
            "contact_email": "ali@gmail.com",
            "bank_name": "Delta Commercial Bank",
            "iban": None,
        }
    )
    assert set(reasons) == {
        "MISSING_FIELD:iban",
        "TAX_ID_INVALID",
        "CR_INVALID",
        "OUT_OF_SCOPE_CATEGORY",
        "MOBILE_INVALID",
    }
    assert warnings == ["FREE_EMAIL_DOMAIN"]


if __name__ == "__main__":
    test_iban_section_3_1_examples()
    test_tax_id_normalization_and_validation()
    test_bank_name_matching()
    test_cr_validation()
    test_mobile_and_email_and_category()
    test_required_fields_and_name_matching()
    test_combined_field_validation_lists_all_reasons()
    print("All validator checks passed!")
