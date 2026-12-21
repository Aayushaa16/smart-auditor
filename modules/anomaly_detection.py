"""
anomaly_detection.py
----------------------
Phase III — Anomaly & Risk Detection Rules.

Implements four independent, targeted tests:
    1. Round-number testing
    2. Weekend / off-hours posting
    3. Duplicate & split-invoice testing
    4. Ghost vendor (employee/vendor master cross-reference)

Each test returns its own findings DataFrame with a consistent shape so
Phase IV can consolidate them into a single risk register.
"""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

import pandas as pd

import config

FINDING_COLUMNS = ["entry_id", "date", "test", "risk_detail", "amount"]


def _empty_findings():
    return pd.DataFrame(columns=FINDING_COLUMNS)


def _amount(row):
    return row["debit"] if row["debit"] else row["credit"]


# ---------------------------------------------------------------------------
# Test 1: Round-number testing
# ---------------------------------------------------------------------------
def test_round_numbers(df, min_amount=None, trailing_zeros=None):
    """
    Flag transactions at/above min_amount whose amount, in cents, ends in
    `trailing_zeros` zeros before the decimal (e.g. 50000.00 has 3+
    trailing zeros: ...000.00). Large, perfectly round amounts are
    statistically unlikely to occur organically and often indicate manual
    adjustments or estimates.
    """
    min_amount = min_amount if min_amount is not None else config.ROUND_NUMBER_MIN_AMOUNT
    trailing_zeros = trailing_zeros if trailing_zeros is not None else config.ROUND_NUMBER_TRAILING_ZEROS
    divisor = 10 ** trailing_zeros

    amounts = df["debit"].fillna(0) + df["credit"].fillna(0)
    is_round = (amounts >= min_amount) & (amounts % divisor == 0) & ((amounts * 100) % 100 == 0)
    flagged = df.loc[is_round].copy()

    if flagged.empty:
        return _empty_findings()

    return pd.DataFrame({
        "entry_id": flagged["entry_id"],
        "date": flagged["date"],
        "test": "Round-number transaction",
        "risk_detail": flagged.apply(
            lambda r: f"Amount ${_amount(r):,.2f} is a round figure >= ${min_amount:,.0f}", axis=1
        ),
        "amount": amounts.loc[flagged.index],
    })


# ---------------------------------------------------------------------------
# Test 2: Weekend / off-hours posting
# ---------------------------------------------------------------------------
def test_off_hours_posting(df, start_hour=None, end_hour=None):
    """
    Flag entries posted on a weekend, or on a weekday between start_hour
    and end_hour (wrapping past midnight). Postings outside normal
    business hours may indicate circumvention of segregation-of-duties
    controls or unauthorized system access.
    """
    start_hour = start_hour if start_hour is not None else config.OFF_HOURS_START
    end_hour = end_hour if end_hour is not None else config.OFF_HOURS_END

    is_weekend = df["date"].dt.weekday >= 5
    hour = df["date"].dt.hour
    is_off_hours = (hour >= start_hour) | (hour < end_hour)

    mask = is_weekend | is_off_hours
    flagged = df.loc[mask].copy()

    if flagged.empty:
        return _empty_findings()

    def _reason(row):
        reasons = []
        if row["date"].weekday() >= 5:
            reasons.append(f"weekend ({row['date'].strftime('%A')})")
        if hour.loc[row.name] >= start_hour or hour.loc[row.name] < end_hour:
            reasons.append(f"off-hours ({row['date'].strftime('%H:%M')})")
        return "Posted " + " and ".join(reasons)

    return pd.DataFrame({
        "entry_id": flagged["entry_id"],
        "date": flagged["date"],
        "test": "Weekend / off-hours posting",
        "risk_detail": flagged.apply(_reason, axis=1),
        "amount": flagged["debit"].fillna(0) + flagged["credit"].fillna(0),
    })


# ---------------------------------------------------------------------------
# Test 3: Duplicate & split-invoice testing
# ---------------------------------------------------------------------------
def test_duplicate_payments(df, window_hours=None):
    """
    Flag pairs of payments to the same vendor, for the same amount,
    posted within `window_hours` of each other. A recognized indicator of
    duplicate-payment error or intentional double billing.
    """
    window_hours = window_hours if window_hours is not None else config.DUPLICATE_PAYMENT_WINDOW_HOURS

    tx = df.copy()
    tx["amount"] = tx["debit"].fillna(0) + tx["credit"].fillna(0)
    tx = tx[(tx["vendor_id"].notna()) & (tx["amount"] > 0)].sort_values(["vendor_id", "amount", "date"])

    findings = []
    for (_vendor, _amount), group in tx.groupby(["vendor_id", "amount"]):
        if len(group) < 2:
            continue
        group = group.sort_values("date")
        dates = group["date"].tolist()
        entry_ids = group["entry_id"].tolist()
        for i in range(len(dates) - 1):
            gap = (dates[i + 1] - dates[i]).total_seconds() / 3600.0
            if gap <= window_hours:
                for idx in (i, i + 1):
                    findings.append({
                        "entry_id": entry_ids[idx],
                        "date": dates[idx],
                        "test": "Duplicate payment",
                        "risk_detail": (
                            f"${group['amount'].iloc[0]:,.2f} to vendor {group['vendor_id'].iloc[0]} "
                            f"paired with {entry_ids[i + 1 if idx == i else i]} within {gap:.1f}h"
                        ),
                        "amount": group["amount"].iloc[0],
                    })

    if not findings:
        return _empty_findings()

    result = pd.DataFrame(findings, columns=FINDING_COLUMNS)
    return result.drop_duplicates(subset=["entry_id", "test"]).reset_index(drop=True)


def test_split_invoices(df, approval_limit=None, band=None, window_hours=None):
    """
    Flag pairs of payments to the same vendor, both just under the
    manager approval limit (within `band`), posted within `window_hours`
    of each other — a pattern consistent with deliberately splitting an
    invoice to avoid triggering approval review.
    """
    approval_limit = approval_limit if approval_limit is not None else config.MANAGER_APPROVAL_LIMIT
    band = band if band is not None else config.SPLIT_INVOICE_BAND
    window_hours = window_hours if window_hours is not None else config.DUPLICATE_PAYMENT_WINDOW_HOURS
    lower_bound = approval_limit - band

    tx = df.copy()
    tx["amount"] = tx["debit"].fillna(0) + tx["credit"].fillna(0)
    tx = tx[
        (tx["vendor_id"].notna()) & (tx["amount"] >= lower_bound) & (tx["amount"] < approval_limit)
    ].sort_values(["vendor_id", "date"])

    findings = []
    for _vendor, group in tx.groupby("vendor_id"):
        if len(group) < 2:
            continue
        group = group.sort_values("date").reset_index(drop=True)
        for i in range(len(group) - 1):
            gap = (group.loc[i + 1, "date"] - group.loc[i, "date"]).total_seconds() / 3600.0
            if gap <= window_hours:
                for idx in (i, i + 1):
                    findings.append({
                        "entry_id": group.loc[idx, "entry_id"],
                        "date": group.loc[idx, "date"],
                        "test": "Split invoice near approval limit",
                        "risk_detail": (
                            f"${group.loc[idx, 'amount']:,.2f} to vendor {group.loc[idx, 'vendor_id']}, "
                            f"just under ${approval_limit:,.0f} approval limit, "
                            f"paired with a second payment within {gap:.1f}h"
                        ),
                        "amount": group.loc[idx, "amount"],
                    })

    if not findings:
        return _empty_findings()

    result = pd.DataFrame(findings, columns=FINDING_COLUMNS)
    return result.drop_duplicates(subset=["entry_id", "test"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Test 4: Ghost vendor match
# ---------------------------------------------------------------------------
def test_ghost_vendors(df, vendor_df, employee_df):
    """
    Cross-reference the vendor master against the employee master for
    matching bank account numbers or addresses. A vendor sharing banking
    or address details with an employee is a strong indicator of a
    fictitious ("ghost") vendor scheme.
    """
    merged_bank = vendor_df.merge(
        employee_df, on="bank_account", suffixes=("_vendor", "_employee")
    )
    merged_address = vendor_df.merge(
        employee_df, on="address", suffixes=("_vendor", "_employee")
    )

    matches = pd.concat([
        merged_bank.assign(match_type="bank_account"),
        merged_address.assign(match_type="address"),
    ], ignore_index=True).drop_duplicates(subset=["vendor_id", "employee_id", "match_type"])

    if matches.empty:
        return _empty_findings(), pd.DataFrame()

    tx = df.copy()
    tx["amount"] = tx["debit"].fillna(0) + tx["credit"].fillna(0)
    flagged_vendor_ids = set(matches["vendor_id"])
    flagged_tx = tx[tx["vendor_id"].isin(flagged_vendor_ids)]

    findings = []
    for _, row in flagged_tx.iterrows():
        match_rows = matches[matches["vendor_id"] == row["vendor_id"]]
        for _, m in match_rows.iterrows():
            findings.append({
                "entry_id": row["entry_id"],
                "date": row["date"],
                "test": "Ghost vendor match",
                "risk_detail": (
                    f"Vendor {row['vendor_id']} shares {m['match_type']} with employee {m['employee_id']}"
                ),
                "amount": row["amount"],
            })

    result = pd.DataFrame(findings, columns=FINDING_COLUMNS) if findings else _empty_findings()
    return result, matches


# ---------------------------------------------------------------------------
# Consolidated runner
# ---------------------------------------------------------------------------
def run_all_tests(df, vendor_df, employee_df):
    ghost_findings, ghost_matches = test_ghost_vendors(df, vendor_df, employee_df)

    all_findings = pd.concat([
        test_round_numbers(df),
        test_off_hours_posting(df),
        test_duplicate_payments(df),
        test_split_invoices(df),
        ghost_findings,
    ], ignore_index=True)

    return all_findings, ghost_matches


if __name__ == "__main__":
    from modules.data_validation import load_ledger, run_reconciliation

    ledger = load_ledger()
    clean, _, _ = run_reconciliation(ledger)
    vendor_df = pd.read_csv(config.VENDOR_MASTER_PATH)
    employee_df = pd.read_csv(config.EMPLOYEE_MASTER_PATH)

    findings, ghost_matches = run_all_tests(clean, vendor_df, employee_df)

    print(f"Total risk findings: {len(findings)}")
    print(findings.sort_values("test").to_string(index=False))

    if not ghost_matches.empty:
        print("\nGhost vendor master-file matches:")
        print(ghost_matches[["vendor_id", "vendor_name", "employee_id", "employee_name", "match_type"]].to_string(index=False))
