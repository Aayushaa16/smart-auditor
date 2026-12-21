"""
data_ingestion.py
-------------------
Ingests real-world company financial spreadsheets into the pipeline's
canonical schema. Real companies never label columns identically ("Debit"
vs "DR" vs "Debit Amount" vs "debit_amt"), so instead of hardcoding one
schema, this module maps common column-name variants onto canonical names
via a configurable alias table, and supports multiple statement types.

Supported statement types (see STATEMENT_SCHEMAS below):
    - general_ledger     (feeds Phases I-IV directly, same as before)
    - trial_balance
    - balance_sheet
    - income_statement
    - cash_flow_statement
    - payroll_register

Only 'general_ledger' currently feeds the existing audit tests as-is,
since Phases I-III were built around transaction-level detail. The other
statement types are ingested and normalized so they're available for
tie-out checks (e.g., does the trial balance foot to the balance sheet?)
and for the Phase IV report — see reconciliation_checks.py for the
cross-statement tie-out logic that consumes them.

USAGE:
    from modules.data_ingestion import ingest_file

    df, unmapped_columns = ingest_file("company_data/general_ledger.xlsx", "general_ledger")
"""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

import pandas as pd

# ---------------------------------------------------------------------------
# Canonical schema + accepted aliases per statement type.
# Add new aliases here as you encounter real client column-naming variants
# — this list is meant to grow over time rather than be exhaustive up front.
# ---------------------------------------------------------------------------
STATEMENT_SCHEMAS = {
    "general_ledger": {
        "entry_id":     ["entry_id", "je_number", "journal_entry", "transaction_id", "id", "reference"],
        "date":         ["date", "posting_date", "transaction_date", "post_date", "entry_date"],
        "account_code": ["account_code", "account_number", "gl_account", "account_no", "acct_no"],
        "account_name": ["account_name", "account_description", "account", "gl_account_name"],
        "department":   ["department", "dept", "cost_center", "division"],
        "vendor_id":    ["vendor_id", "vendor_number", "supplier_id", "payee_id"],
        "employee_id":  ["employee_id", "emp_id", "staff_id"],
        "description":  ["description", "memo", "narrative", "line_description"],
        "debit":        ["debit", "dr", "debit_amount", "debit_amt"],
        "credit":       ["credit", "cr", "credit_amount", "credit_amt"],
    },
    "trial_balance": {
        "account_code":   ["account_code", "account_number", "gl_account", "acct_no"],
        "account_name":   ["account_name", "account_description", "account"],
        "beginning_balance": ["beginning_balance", "opening_balance", "bal_forward"],
        "debit":          ["debit", "dr", "period_debit", "total_debit"],
        "credit":         ["credit", "cr", "period_credit", "total_credit"],
        "ending_balance": ["ending_balance", "closing_balance", "balance"],
    },
    "balance_sheet": {
        "line_item":  ["line_item", "account", "description", "category"],
        "category":   ["category", "section", "classification"],  # e.g. Asset/Liability/Equity
        "amount":     ["amount", "balance", "value", "current_period"],
        "prior_period_amount": ["prior_period_amount", "prior_year", "comparative_amount"],
    },
    "income_statement": {
        "line_item":  ["line_item", "account", "description", "category"],
        "category":   ["category", "section", "classification"],  # e.g. Revenue/Expense
        "amount":     ["amount", "value", "current_period"],
        "prior_period_amount": ["prior_period_amount", "prior_year", "comparative_amount"],
    },
    "cash_flow_statement": {
        "line_item":  ["line_item", "account", "description"],
        "category":   ["category", "section"],  # Operating/Investing/Financing
        "amount":     ["amount", "value", "current_period"],
    },
    "payroll_register": {
        "employee_id":   ["employee_id", "emp_id", "staff_id"],
        "employee_name": ["employee_name", "name", "employee"],
        "pay_date":      ["pay_date", "payment_date", "date"],
        "department":    ["department", "dept"],
        "gross_pay":     ["gross_pay", "gross_wages", "gross"],
        "deductions":    ["deductions", "total_deductions"],
        "net_pay":       ["net_pay", "net_wages", "net"],
        "bank_account":  ["bank_account", "direct_deposit_account", "account_number"],
    },
}


class SchemaMappingError(Exception):
    """Raised when a required column can't be matched to any known alias."""


def _normalize(col_name):
    return str(col_name).strip().lower().replace(" ", "_").replace("-", "_")


def map_columns(df, statement_type, required=None):
    """
    Rename df's columns to canonical names based on STATEMENT_SCHEMAS
    aliases. Returns (mapped_df, unmapped_original_columns).

    `required` is a list of canonical field names that must be present or
    a SchemaMappingError is raised, listing what couldn't be matched —
    surfaced to the user so they can either rename a column or add a new
    alias to STATEMENT_SCHEMAS.
    """
    if statement_type not in STATEMENT_SCHEMAS:
        raise ValueError(
            f"Unknown statement_type '{statement_type}'. "
            f"Supported: {list(STATEMENT_SCHEMAS.keys())}"
        )

    schema = STATEMENT_SCHEMAS[statement_type]
    normalized_to_original = {_normalize(c): c for c in df.columns}

    rename_map = {}
    matched_canonical = set()
    for canonical, aliases in schema.items():
        for alias in aliases:
            if alias in normalized_to_original:
                rename_map[normalized_to_original[alias]] = canonical
                matched_canonical.add(canonical)
                break

    mapped_df = df.rename(columns=rename_map)
    unmapped = [c for c in df.columns if c not in rename_map]

    # Ensure every canonical field for this statement type exists, even if
    # the source file didn't have a matching column — downstream modules
    # expect the full canonical schema and shouldn't have to guard against
    # missing optional columns (e.g. vendor_id on a ledger with no AP detail).
    for canonical in schema.keys():
        if canonical not in mapped_df.columns:
            mapped_df[canonical] = pd.NA

    required = required or []
    missing_required = [f for f in required if f not in matched_canonical]
    if missing_required:
        raise SchemaMappingError(
            f"Could not find columns for required field(s) {missing_required} "
            f"in statement_type='{statement_type}'. "
            f"Source columns were: {list(df.columns)}. "
            f"Either rename the source column(s) or add an alias to "
            f"STATEMENT_SCHEMAS['{statement_type}'] in data_ingestion.py."
        )

    return mapped_df, unmapped


def read_spreadsheet(path):
    """Load a CSV or Excel file into a DataFrame, sheet-agnostic for .xlsx."""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xls"):
        return pd.read_excel(path)
    return pd.read_csv(path)


DATE_FIELDS = {"date", "pay_date", "invoice_date", "due_date"}


def ingest_file(path, statement_type, required=None):
    """
    Load a spreadsheet and map it to the canonical schema for
    statement_type. Returns (mapped_df, unmapped_columns).
    """
    raw_df = read_spreadsheet(path)
    mapped_df, unmapped = map_columns(raw_df, statement_type, required=required)

    for date_field in DATE_FIELDS & set(mapped_df.columns):
        mapped_df[date_field] = pd.to_datetime(mapped_df[date_field], errors="coerce")

    return mapped_df, unmapped


REQUIRED_FIELDS_BY_TYPE = {
    "general_ledger": ["entry_id", "date", "account_code", "debit", "credit"],
    "trial_balance": ["account_code", "debit", "credit"],
    "balance_sheet": ["line_item", "amount"],
    "income_statement": ["line_item", "amount"],
    "cash_flow_statement": ["line_item", "amount"],
    "payroll_register": ["employee_id", "gross_pay", "net_pay"],
}


def ingest_company_folder(folder_path):
    """
    Convenience loader: scans a folder for files matching each statement
    type by filename keyword (e.g. any file with 'ledger' in the name is
    treated as general_ledger) and ingests whichever are found. Returns a
    dict of {statement_type: (mapped_df, unmapped_columns)} for files that
    were found and successfully mapped, plus a list of (filename, error)
    for files that failed mapping.
    """
    folder_path = Path(folder_path)
    filename_keywords = {
        "general_ledger": ["ledger", "gl", "journal"],
        "trial_balance": ["trial_balance", "tb"],
        "balance_sheet": ["balance_sheet", "bs"],
        "income_statement": ["income_statement", "p&l", "profit_and_loss", "pnl"],
        "cash_flow_statement": ["cash_flow", "cashflow"],
        "payroll_register": ["payroll"],
    }

    results = {}
    errors = []
    candidate_files = [f for f in folder_path.glob("*") if f.suffix.lower() in (".csv", ".xlsx", ".xls")]

    for statement_type, keywords in filename_keywords.items():
        match = next(
            (f for f in candidate_files if any(kw in f.stem.lower() for kw in keywords)),
            None,
        )
        if match is None:
            continue
        try:
            required = REQUIRED_FIELDS_BY_TYPE.get(statement_type)
            mapped_df, unmapped = ingest_file(match, statement_type, required=required)
            results[statement_type] = (mapped_df, unmapped, match.name)
        except SchemaMappingError as e:
            errors.append((match.name, str(e)))

    return results, errors


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Ingest a company financial spreadsheet into the canonical schema.")
    parser.add_argument("path", help="Path to the spreadsheet (CSV or Excel)")
    parser.add_argument("statement_type", choices=list(STATEMENT_SCHEMAS.keys()))
    args = parser.parse_args()

    required = REQUIRED_FIELDS_BY_TYPE.get(args.statement_type)
    try:
        mapped_df, unmapped = ingest_file(args.path, args.statement_type, required=required)
        print(f"Mapped {len(mapped_df)} rows.")
        print(f"Canonical columns found: {[c for c in mapped_df.columns if c not in unmapped]}")
        if unmapped:
            print(f"Unmapped source columns (kept as-is, not used by the pipeline): {unmapped}")
        print("\nPreview:")
        print(mapped_df.head().to_string(index=False))
    except SchemaMappingError as e:
        print(f"Mapping failed: {e}")
