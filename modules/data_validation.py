"""
data_validation.py
-------------------
Phase I — Automated Data Cleaning & Reconciliation.

Loads the raw ledger extract and performs completeness/consistency testing:
    - missing/null required fields
    - unposted (incomplete) journal entries
    - formatting errors on numeric/date fields
    - debit/credit entries that do not balance to zero

Every check appends rows to a shared "exceptions" DataFrame so Phase IV can
report on all of them together.
"""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

import pandas as pd

import config

REQUIRED_FIELDS = ["entry_id", "date", "account_code", "debit", "credit"]


def load_ledger(path=None):
    """Load the ledger CSV into a DataFrame with parsed dates and numeric amounts."""
    path = path or config.LEDGER_PATH
    df = pd.read_csv(path, parse_dates=["date"])
    df["debit"] = pd.to_numeric(df["debit"], errors="coerce")
    df["credit"] = pd.to_numeric(df["credit"], errors="coerce")
    return df


def _make_exception_rows(df, mask, reason):
    """Build exception rows for every entry_id where mask is True."""
    flagged = df.loc[mask].copy()
    if flagged.empty:
        return pd.DataFrame(columns=["entry_id", "date", "reason", "detail"])
    return pd.DataFrame({
        "entry_id": flagged["entry_id"],
        "date": flagged.get("date"),
        "reason": reason,
        "detail": flagged.apply(
            lambda r: f"debit={r.get('debit')}, credit={r.get('credit')}", axis=1
        ),
    })


def check_missing_data(df):
    """Flag rows with missing values in any required field."""
    mask = df[REQUIRED_FIELDS].isna().any(axis=1)
    return _make_exception_rows(df, mask, "Missing required field")


def check_unposted_entries(df):
    """
    Flag entries with no amount posted at all (both debit and credit are
    zero/blank), which typically indicates an incomplete or suspended entry.
    """
    mask = (df["debit"].fillna(0) == 0) & (df["credit"].fillna(0) == 0)
    return _make_exception_rows(df, mask, "Unposted / zero-amount entry")


def check_formatting_errors(df):
    """Flag rows where debit/credit could not be parsed as numeric, or amounts are negative."""
    numeric_error_mask = df["debit"].isna() | df["credit"].isna()
    negative_mask = (df["debit"].fillna(0) < 0) | (df["credit"].fillna(0) < 0)
    mask = numeric_error_mask | negative_mask
    return _make_exception_rows(df, mask, "Formatting error (non-numeric or negative amount)")


def check_both_sides_populated(df):
    """
    Line-level error: both debit and credit populated on the same
    transaction line. This ledger extract records one leg per row (a
    transaction posts to either debit or credit, not both), so a line
    with both populated indicates a data-entry error.
    """
    mask = (df["debit"].fillna(0) != 0) & (df["credit"].fillna(0) != 0)
    return _make_exception_rows(df, mask, "Both debit and credit populated on one line")


def check_ledger_balance(df, tolerance=None):
    """
    Trial-balance-style reconciliation: in a single-sided transaction
    extract like this one, individual lines are not expected to net to
    zero — the population as a whole should. Sum all debits and all
    credits across the clean population and confirm they net to zero
    within tolerance. A material imbalance signals an incomplete extract,
    unposted entries, or a cutoff issue rather than any one bad line.

    Returns a one-row summary DataFrame (not per-transaction exceptions).
    """
    tolerance = tolerance if tolerance is not None else config.BALANCE_TOLERANCE

    total_debit = df["debit"].fillna(0).sum()
    total_credit = df["credit"].fillna(0).sum()
    diff = total_debit - total_credit
    in_balance = abs(diff) <= tolerance

    return pd.DataFrame([{
        "total_debit": round(total_debit, 2),
        "total_credit": round(total_credit, 2),
        "difference": round(diff, 2),
        "in_balance": in_balance,
    }])


def run_reconciliation(df=None):
    """
    Run all Phase I checks and return (clean_df, exceptions_df, balance_summary).
    clean_df excludes rows that failed any line-level check, for use in
    later phases that require a clean population; exceptions_df is the
    full line-level findings log; balance_summary is the trial-balance
    reconciliation result for the population as a whole.
    """
    df = df if df is not None else load_ledger()

    exceptions = pd.concat([
        check_missing_data(df),
        check_unposted_entries(df),
        check_formatting_errors(df),
        check_both_sides_populated(df),
    ], ignore_index=True)

    flagged_ids = set(exceptions["entry_id"].dropna())
    clean_df = df[~df["entry_id"].isin(flagged_ids)].copy()

    balance_summary = check_ledger_balance(clean_df)

    return clean_df, exceptions, balance_summary


if __name__ == "__main__":
    ledger = load_ledger()
    clean, exceptions, balance_summary = run_reconciliation(ledger)
    print(f"Loaded {len(ledger)} transactions.")
    print(f"Phase I line-level exceptions found: {len(exceptions)}")
    print(exceptions.to_string(index=False))
    print(f"\nClean population for downstream phases: {len(clean)} transactions.")
    print("\nTrial balance reconciliation:")
    print(balance_summary.to_string(index=False))
