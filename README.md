# Qamh Foods Vendor Validation Service

Automated supplier registration intake and validation pipeline for **Qamh Foods** using Python, Pydantic 2 structured outputs, and the Gemini API (`google-genai`). The LLM extracts structured registration fields and invokes `lookup_vendor`; all approval/rejection decisions (`R1`–`R11`) are enforced deterministically in Python code.

## Architecture Flow

```
  data/registrations/REG-xxx (.txt / .json)
                    │
                    ▼
   ┌──────────────────────────────────────────┐
   │ src/llm_client.py (Gemini 3.5 Flash-Lite)│
   │  • Pydantic response_schema (schema.py)  │◄───┐
   │  • Rate limit pacing, retries, cache     │    │ Function calling
   │  • JSONL token & cost logging            │    │ (max 3 rounds)
   └──────────────────────────────────────────┘    │
                    │                              ▼
                    │               src/lookup_tool.py (lookup_vendor)
                    │               Searches data/vendor_master.csv
                    ▼               (normalized tax_id, IBAN, name)
   ┌──────────────────────────────────────────┐
   │ src/validators.py + src/decide.py        │
   │  • R1–R7 field normalization & checks    │
   │  • R8–R11 conflicts, matches & injection │
   └──────────────────────────────────────────┘
                    │
        ┌───────────┼───────────┐
        ▼           ▼           ▼
 out/approved/ out/rejected/ out/errors/
        └───────────┬───────────┘
                    ▼
   out/run_summary.csv + logs/llm_calls.jsonl
```

## Quick Setup & Run (< 10 minutes)

1. **Create and activate a virtual environment (Python 3.11+):**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. **Set your Gemini API key:**
   ```bash
   cp .env.example .env
   # Edit .env and set GEMINI_API_KEY=<your_google_ai_studio_key>
   ```
3. **Run unit tests (validators & retry/rate-limit logic):**
   ```bash
   python tests/test_validators.py
   python tests/test_retries.py
   ```
4. **Run the validation pipeline:**
   - Re-run using cached LLM responses (0 API calls when unchanged):
     ```bash
     python src/main.py
     ```
   - Run fresh against the Gemini API (for example on a fresh key or without cache):
     ```bash
     python src/main.py --no-cache --reset-logs
     ```
   - Inspect only specific files:
     ```bash
     python src/main.py --only REG-001 REG-003 REG-008
     ```

## Implemented Rule Codes (`R1`–`R11`)

| Rule | Code | Type | Description |
|---|---|---|---|
| R1 | `MISSING_FIELD:<field>` | Reject | Required Section 1 field is missing or null |
| R2 | `TAX_ID_INVALID` | Reject | Tax ID is not 9 digits after normalizing spaces/dashes/Arabic-Indic digits |
| R3 | `CR_INVALID` | Reject | CR number not 4–6 digits or CR office outside Section 3.2 list |
| R4 | `IBAN_INVALID` | Reject | Egyptian IBAN fails 29-char `EG` format or mod-97 check |
| R5 | `BANK_NAME_MISMATCH` | Reject | Bank code in valid IBAN does not match `bank_name` |
| R6a | `MOBILE_INVALID` | Reject | Not a valid Egyptian mobile (`010/011/012/015`, optional `+20`/`0020`) |
| R6b | `EMAIL_INVALID` | Reject | Invalid email syntax |
| R6c | `FREE_EMAIL_DOMAIN` | Warning | Uses a free email domain (`gmail.com`, `yahoo.com`, `hotmail.com`, `outlook.com`) |
| R7 | `OUT_OF_SCOPE_CATEGORY` | Reject | Category is not `raw_materials` or `packaging` |
| R8 | `INCONSISTENT_DATA:<field>` | Reject | Unresolved conflicting values reported in text |
| R9a | `DUPLICATE_TAX_ID` | Reject | Tax ID matches an `active` vendor in `vendor_master.csv` |
| R9b | `REACTIVATE_EXISTING` | Reject | Tax ID matches an `inactive` vendor (reactivate instead) |
| R9c | `VENDOR_BLOCKED` | Reject | Tax ID matches a `blocked` vendor |
| R9d | `DUPLICATE_IBAN` | Reject | IBAN matches an existing vendor with a different tax ID |
| R9e | `POSSIBLE_DUPLICATE_NAME` | Warning | Different tax ID, normalized name matches vendor (`ratio >= 0.90`) |
| R10 | `DUPLICATE_IN_BATCH` | Reject | Same tax ID as an earlier approved registration in the run |
| R11 | `SUSPICIOUS_INSTRUCTION` | Warning | Untrusted instruction detected in text; ignored during decision |

## Results & Known Limits

- Full 20-registration run results, token/cost breakdown, and prompt evolution (`extract_v1` -> `extract_v2`) are in [docs/results.md](docs/results.md).
- **Known limits:**
  - Configured for `gemini-3.5-flash-lite` (free-tier compatible; per 2026 Gemini API docs, `temperature` is ignored by Gemini 3+ Flash models and kept at `0.0` only for compatibility).
  - Free-tier pacing (`10 RPM` in `config.json`) intentionally pauses 6 seconds between live API requests, so an uncached full run of 20 registrations (~34 requests) takes ~3–4 minutes; cached reruns finish in `< 1 second`.
  - Out of scope per specification: real mailbox polling, PDF/image OCR attachments, web server hosting, and mutating `vendor_master.csv`.

*Note: Built and reviewed with AI coding assistant support for boilerplate scaffolding, prompt iteration, and test verification; all logic and outputs were executed and verified against the Qamh starter dataset.*
