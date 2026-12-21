"""
run_company_audit.py
----------------------
Entry point for auditing a REAL company's data instead of the mock ledger.

Point this at a folder containing the company's exported spreadsheets
(and optionally a subfolder of invoice PDFs), and it will:
    1. Ingest whichever statement files it finds (data_ingestion.py)
    2. Run the existing Phase I-III audit tests against the general ledger
    3. Extract and match any invoice PDFs against the ledger
    4. Produce the same Excel dashboard as before, plus a data-quality
       report on what could/couldn't be ingested

USAGE:
    python run_company_audit.py path/to/company_data_folder

EXPECTED FOLDER LAYOUT (all optional except general ledger, which Phases
I-III require):
    company_data_folder/
        general_ledger.xlsx          (or .csv — filename must contain 'ledger', 'gl', or 'journal')
        trial_balance.xlsx           (optional)
        balance_sheet.xlsx           (optional)
        income_statement.xlsx        (optional)
        cash_flow_statement.xlsx     (optional)
        payroll_register.xlsx        (optional)
        vendor_master.csv            (required for ghost-vendor test — same schema as before)
        employee_master.csv          (required for ghost-vendor test — same schema as before)
        invoices/                    (optional — folder of PDF invoices)
            *.pdf

See data_ingestion.py's STATEMENT_SCHEMAS for the column names/aliases
each file type needs.
"""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))

import pandas as pd

import config
from modules.data_ingestion import ingest_company_folder, SchemaMappingError
from modules.data_validation import run_reconciliation
from modules.benford_analysis import analyze_overall, analyze_by_group, plot_benford_comparison
from modules.anomaly_detection import run_all_tests
from modules.document_extraction import extract_invoices_from_folder, match_invoices_to_ledger
from modules.report_generator import generate_dashboard


def main():
    if len(sys.argv) < 2:
        print("Usage: python run_company_audit.py path/to/company_data_folder")
        sys.exit(1)

    folder = Path(sys.argv[1])
    if not folder.exists():
        print(f"Folder not found: {folder}")
        sys.exit(1)

    print("=" * 70)
    print(f"SMART AUDITOR — Company Audit: {folder.name}")
    print("=" * 70)

    # --- Ingest whatever statement files are present ------------------------
    print("\n[Ingestion] Scanning folder for financial statements...")
    results, errors = ingest_company_folder(folder)
    for statement_type, (df, unmapped, filename) in results.items():
        print(f"  Found {filename} -> {statement_type} ({len(df)} rows)")
        if unmapped:
            print(f"    Note: {len(unmapped)} column(s) not mapped: {unmapped}")
    for filename, error in errors:
        print(f"  COULD NOT INGEST {filename}: {error}")

    if "general_ledger" not in results:
        print("\nNo general ledger file found (filename must contain 'ledger', 'gl', or 'journal').")
        print("Phases I-III require a general ledger — stopping here.")
        sys.exit(1)

    ledger, _, _ = results["general_ledger"]

    vendor_path = folder / "vendor_master.csv"
    employee_path = folder / "employee_master.csv"
    if not vendor_path.exists() or not employee_path.exists():
        print("\nvendor_master.csv and/or employee_master.csv not found — "
              "the ghost-vendor test will be skipped.")
        vendor_df = pd.DataFrame(columns=["vendor_id", "vendor_name", "bank_account", "address"])
        employee_df = pd.DataFrame(columns=["employee_id", "employee_name", "bank_account", "address"])
    else:
        vendor_df = pd.read_csv(vendor_path)
        employee_df = pd.read_csv(employee_path)

    # --- Phase I ---------------------------------------------------------
    print("\n[Phase I] Data validation & reconciliation...")
    clean, exceptions, balance_summary = run_reconciliation(ledger)
    print(f"  {len(exceptions)} line-level exceptions found.")
    print(f"  Trial balance: {'in balance' if bool(balance_summary.iloc[0]['in_balance']) else 'OUT OF BALANCE'} "
          f"(diff ${balance_summary.iloc[0]['difference']:,.2f})")

    # --- Phase II ----------------------------------------------------------
    print("\n[Phase II] Benford's Law analysis...")
    overall = analyze_overall(clean)
    print(f"  Overall MAD={overall['mad']:.5f} -> {overall['conformity']}")
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    plot_benford_comparison(overall["observed"], save_path=config.BENFORD_CHART_PATH)

    # --- Phase III -----------------------------------------------------------
    print("\n[Phase III] Anomaly & risk detection rules...")
    findings, ghost_matches = run_all_tests(clean, vendor_df, employee_df)
    print(f"  {len(findings)} risk findings.")

    # --- Invoice matching (if invoices/ subfolder present) --------------------
    invoices_folder = folder / "invoices"
    if invoices_folder.exists():
        print(f"\n[Documents] Extracting invoices from {invoices_folder}...")
        invoice_df = extract_invoices_from_folder(invoices_folder)
        print(f"  Extracted {len(invoice_df)} invoice(s).")
        if not invoice_df.empty:
            matched, unmatched = match_invoices_to_ledger(invoice_df, clean)
            print(f"  {len(matched)} matched to a ledger entry, {len(unmatched)} did not match.")
            if not unmatched.empty:
                print("  Unmatched invoices (review manually):")
                for _, row in unmatched.iterrows():
                    print(f"    - {row.get('file')}: {row.get('match_status')}")

    # --- Phase IV: dashboard --------------------------------------------------
    print("\n[Phase IV] Generating executive audit dashboard...")
    dashboard_path = generate_dashboard(clean, exceptions, balance_summary, findings, ghost_matches)
    print(f"  Dashboard written to {dashboard_path}")

    print("\n" + "=" * 70)
    print("Company audit complete.")
    print("=" * 70)


if __name__ == "__main__":
    main()
