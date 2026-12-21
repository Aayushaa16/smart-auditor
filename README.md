# Smart Auditor — Automated CAAT Pipeline

A Python pipeline that runs automated audit procedures against a corporate
transaction ledger: data validation and reconciliation, Benford's Law
fraud detection, rules-based anomaly detection, and an executive Excel
dashboard.

## Project structure

```
smart_auditor/
├── main.py                       # Entry point — runs all four phases
├── config.py                     # Thresholds, file paths, parameters
├── requirements.txt
├── data/
│   ├── generate_mock_data.py     # Builds a synthetic ledger with planted anomalies
│   ├── ledger.csv                # (generated) transaction ledger
│   ├── vendor_master.csv         # (generated) vendor master file
│   └── employee_master.csv       # (generated) employee master file
├── modules/
│   ├── data_validation.py        # Phase I — cleaning & reconciliation
│   ├── benford_analysis.py       # Phase II — Benford's Law analysis
│   ├── anomaly_detection.py      # Phase III — risk detection rules
│   └── report_generator.py       # Phase IV — Excel dashboard export
└── output/
    ├── audit_dashboard.xlsx      # (generated) formatted findings workbook
    └── benford_analysis.png      # (generated) digit-distribution chart
```

## Setup (VS Code)

1. Open this folder in VS Code (`File > Open Folder...`).
2. Install the **Python** extension (Microsoft) if you don't have it.
3. Open a terminal in VS Code (`` Ctrl+` ``) and create a virtual environment:
   ```
   python -m venv venv
   ```
4. Activate it:
   - Windows: `venv\Scripts\activate`
   - macOS/Linux: `source venv/bin/activate`
5. In VS Code, `Ctrl+Shift+P` → **Python: Select Interpreter** → choose the
   one inside `venv`.
6. Install dependencies:
   ```
   pip install -r requirements.txt
   ```

## Running it

Generate the mock ledger (only needed once, or whenever you want a fresh
dataset):
```
python data/generate_mock_data.py
```
This prints an "answer key" of anomalies it planted — useful for
confirming the detection logic is catching what it should.

Run the full pipeline:
```
python main.py
```
This prints a phase-by-phase summary to the console and writes:
- `output/audit_dashboard.xlsx` — the formatted Excel findings report
- `output/benford_analysis.png` — the digit-distribution chart

You can also run any module standalone to inspect its output in isolation,
e.g. `python modules/data_validation.py` or `python modules/anomaly_detection.py`.

## Using your own data

Point `LEDGER_PATH`, `VENDOR_MASTER_PATH`, and `EMPLOYEE_MASTER_PATH` in
`config.py` at your own files. Your ledger CSV needs these columns:

```
entry_id, date, account_code, account_name, department, vendor_id,
employee_id, description, debit, credit
```

Vendor/employee master files need: `vendor_id`/`employee_id`,
`vendor_name`/`employee_name`, `bank_account`, `address`.

## Auditing a real company's data

`run_company_audit.py` is a separate entry point built for real-world
company exports (not the mock ledger). It doesn't require exact column
names — `modules/data_ingestion.py` maps common naming variants
("JE Number", "DR", "GL Account", etc.) onto the canonical schema
automatically. It also picks up a `general_ledger`, `trial_balance`,
`balance_sheet`, `income_statement`, `cash_flow_statement`, and/or
`payroll_register` file by filename keyword — see
`data_ingestion.py`'s `STATEMENT_SCHEMAS` for the full alias list, and
add new aliases there as you encounter new client formats.

Usage:
```
python run_company_audit.py path/to/company_data_folder
```

Expected folder layout (only the general ledger is required for Phases
I-III to run; everything else is optional):
```
company_data_folder/
    general_ledger.xlsx          (filename must contain 'ledger', 'gl', or 'journal')
    trial_balance.xlsx
    balance_sheet.xlsx
    income_statement.xlsx
    cash_flow_statement.xlsx
    payroll_register.xlsx
    vendor_master.csv            (needed for the ghost-vendor test)
    employee_master.csv          (needed for the ghost-vendor test)
    invoices/
        *.pdf                     (text-based PDFs — see limitations below)
```

### Unstructured documents (invoices, receipts, bank statements)

`modules/document_extraction.py` pulls invoice number, date, vendor,
total, and PO number out of **text-based PDFs** using pattern matching,
and cross-matches extracted invoice totals against the ledger to confirm
each invoice has a corresponding posted transaction.

**Current limitations, honestly:**
- **No OCR yet.** A scanned or photographed receipt/invoice saved as a
  PDF (no selectable text) will extract nothing — `extraction_status`
  will say so explicitly rather than guessing. Adding OCR support
  (`pytesseract` + `pdf2image`) is the natural next step if you need
  scanned-document support.
- **Regex-based, not universal.** The patterns in `INVOICE_PATTERNS`
  work well for consistently-formatted invoices (e.g. everything out of
  the same AP system) but will need new patterns added for unusual
  layouts. Test against a document and check `extraction_status` — it
  flags "PARTIAL" if key fields weren't found, so nothing fails silently.
- **Contracts and tax forms aren't covered.** Those need semantic
  understanding (what a clause means), not pattern matching — a
  meaningfully different problem than pulling a dollar figure off an
  invoice, and out of scope for this module as-is.
- **Bank statement parsing** (`extract_bank_statement_transactions`)
  assumes one transaction per line in `date / description / amount`
  order — common for many banks' text-based statement exports, but
  statements with multi-line transactions or column-gridline layouts
  will need `pdfplumber`'s table extraction mode instead.

## Tuning sensitivity

All thresholds (round-number minimum, off-hours window, approval limit,
Benford conformity bands, etc.) live in `config.py` — adjust them there
rather than in the module code.
