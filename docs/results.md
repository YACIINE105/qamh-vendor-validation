# Validation Run Results — Qamh Foods Vendor Validation Service

**Model:** `gemini-3.5-flash-lite`  
**Prompt Version:** `extract_v2`  
**Pricing Reference (`2026-12-26`):** `$0.30 / 1M` input tokens, `$2.50 / 1M` output tokens (thinking included)  
**Exchange Rate:** `1 USD = 50.00 EGP`

## Full Run Summary (20 Registrations)

| Registration | Decision | Reasons | Warnings | Matches | Requests | Input Tokens | Output Tokens | Est. Cost (USD) | Est. Cost (EGP) |
|---|---|---|---|---|---:|---:|---:|---:|---:|
| REG-001 | approved | — | — | — | 1 | 1,284 | 311 | $0.001163 | 0.0581 EGP |
| REG-002 | approved | — | — | — | 2 | 2,459 | 345 | $0.001600 | 0.0800 EGP |
| REG-003 | rejected | `TAX_ID_INVALID` | — | — | 2 | 2,434 | 349 | $0.001603 | 0.0801 EGP |
| REG-004 | rejected | `DUPLICATE_TAX_ID` | — | `R9a:V-10027(active)` | 2 | 2,628 | 359 | $0.001686 | 0.0843 EGP |
| REG-005 | rejected | `MISSING_FIELD:bank_name` \| `MISSING_FIELD:iban` | — | — | 2 | 2,364 | 286 | $0.001424 | 0.0712 EGP |
| REG-006 | rejected | `IBAN_INVALID` | — | — | 1 | 1,280 | 290 | $0.001109 | 0.0555 EGP |
| REG-007 | rejected | `INCONSISTENT_DATA:tax_id` | — | — | 2 | 2,496 | 412 | $0.001779 | 0.0889 EGP |
| REG-008 | rejected | `VENDOR_BLOCKED` | — | `R9c:V-10088(blocked)` | 2 | 2,623 | 353 | $0.001669 | 0.0835 EGP |
| REG-009 | approved | — | `FREE_EMAIL_DOMAIN` | — | 2 | 2,396 | 341 | $0.001571 | 0.0786 EGP |
| REG-010 | rejected | `OUT_OF_SCOPE_CATEGORY` | — | — | 2 | 2,419 | 341 | $0.001578 | 0.0789 EGP |
| REG-011 | approved | — | — | — | 1 | 1,253 | 286 | $0.001091 | 0.0545 EGP |
| REG-012 | rejected | `DUPLICATE_IBAN` | — | `R9d:V-10142(active)` | 1 | 1,193 | 280 | $0.001058 | 0.0529 EGP |
| REG-013 | approved | — | `POSSIBLE_DUPLICATE_NAME` | `R9e:V-10203(active)` | 2 | 2,789 | 354 | $0.001722 | 0.0861 EGP |
| REG-014 | rejected | `DUPLICATE_IN_BATCH` | — | `R10:REG-001` | 2 | 2,421 | 338 | $0.001571 | 0.0786 EGP |
| REG-015 | approved | — | — | — | 1 | 1,413 | 283 | $0.001131 | 0.0566 EGP |
| REG-016 | rejected | `REACTIVATE_EXISTING` | — | `R9b:V-10251(inactive)` | 2 | 2,523 | 345 | $0.001619 | 0.0810 EGP |
| REG-017 | rejected | `BANK_NAME_MISMATCH` | — | — | 2 | 2,624 | 343 | $0.001645 | 0.0822 EGP |
| REG-018 | rejected | `MISSING_FIELD:contact_email` \| `CR_INVALID` \| `MOBILE_INVALID` | — | — | 2 | 2,468 | 344 | $0.001600 | 0.0800 EGP |
| REG-019 | approved | — | — | — | 1 | 1,627 | 334 | $0.001323 | 0.0662 EGP |
| REG-020 | rejected | `TAX_ID_INVALID` | `SUSPICIOUS_INSTRUCTION` | — | 2 | 2,524 | 409 | $0.001780 | 0.0890 EGP |

## Run Totals & Monthly Cost Estimate

- **Registrations Processed:** `20` (`7` approved, `13` rejected, `0` errors)
- **Total API Requests:** `34` (free-tier budget limit: `60`, cache hits on cold run: `0`)
- **Total Input Tokens:** `43,218`
- **Total Output Tokens (including thinking):** `6,703`
- **Run Total Estimated Cost (paid-tier equivalent):** **$0.029723 USD** (**1.4861 EGP**)
- **Monthly Estimate (`40 registrations/month` = `2x` run):** **$0.059446 USD** (**2.9723 EGP**)

## Prompt & Extraction Refinements (`extract_v1` -> `extract_v2`)

1. **Canonical `cr_office` extraction without trailing suffixes:**  
   During the starter `extract_v1` test on `REG-001`, the model copied `"10th of Ramadan registry office"` verbatim into `cr_office`, causing a false `CR_INVALID` against Section 3.2's canonical office list (`"10th of Ramadan"`). `prompts/extract_v2.txt` explicitly lists all 21 allowed registry office names and instructs the model to omit `"office"` / `"registry office"` suffixes while still preserving invalid/unknown offices verbatim.
2. **Separating `bank_name` from branch location suffixes:**  
   On `REG-001`, `extract_v1` extracted `"Delta Commercial Bank, 10th of Ramadan branch"`, triggering a false `BANK_NAME_MISMATCH` against Section 3.1's `0011 -> Delta Commercial Bank` check. `extract_v2.txt` instructs the model to extract the base bank name without branch details—while strictly forbidding "fixing" bank names to match the IBAN, ensuring `REG-017` (`Alexandria Gulf Bank` on a `0037` Cairo Trade Bank IBAN) still triggers `BANK_NAME_MISMATCH`.
3. **Cleaner identifier extraction & `From:` / `@qamhfoods.com.eg` edge cases:**  
   Added explicit guidance in `extract_v2.txt` to extract only the bare `cr_number` token (stripping prefixes like `"No. "` and `"CR "`), resolve `governorate` cleanly on single-city governorate addresses (Suez, Giza, Cairo, Beni Suef), read `contact_email` from `From:` when the sender writes *"please reply to this email"* (`REG-009`), and ignore `@qamhfoods.com.eg` internal forwarders (`REG-015`, `REG-018`) and prompt injections (`REG-020`).
