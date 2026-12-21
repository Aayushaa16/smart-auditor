"""
generate_mock_data.py
----------------------
Generates a synthetic general ledger, vendor master, and employee master for
testing the Smart Auditor pipeline. A handful of known anomalies are
deliberately planted (and printed to the console) so you have an "answer
key" to verify the detection modules actually catch what they should.

Run directly to (re)generate the mock dataset:
    python data/generate_mock_data.py
"""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

import random
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

import config

random.seed(42)
np.random.seed(42)

N_TRANSACTIONS = 5000
FISCAL_YEAR_START = datetime(2025, 1, 1)
FISCAL_YEAR_END = datetime(2025, 12, 31)

DEPARTMENTS = ["Sales", "Operations", "IT", "Marketing", "Finance", "HR", "Procurement"]
ACCOUNTS = [
    ("1000", "Cash"), ("1200", "Accounts Receivable"), ("1500", "Inventory"),
    ("2000", "Accounts Payable"), ("5000", "COGS"), ("6100", "Travel & Entertainment"),
    ("6200", "Office Supplies"), ("6300", "Professional Fees"), ("6400", "Utilities"),
    ("6500", "Payroll Expense"),
]
EMPLOYEES = [f"EMP{1000 + i}" for i in range(60)]
VENDORS = [f"VEND{2000 + i}" for i in range(40)]


def _benford_amount():
    """
    Generate a dollar amount whose leading digit roughly follows Benford's
    Law, so the 'clean' population of the mock ledger looks like a real
    financial dataset rather than a uniform random one.
    """
    digits = list(range(1, 10))
    weights = [np.log10(1 + 1 / d) for d in digits]
    leading_digit = random.choices(digits, weights=weights, k=1)[0]
    magnitude = random.choice([10, 100, 1000, 10000])
    fraction = random.uniform(0, 1)
    amount = (leading_digit + fraction) * magnitude / 10
    return round(amount, 2)


def _random_datetime_business_hours():
    """Random timestamp within the fiscal year, weighted toward business hours."""
    days_range = (FISCAL_YEAR_END - FISCAL_YEAR_START).days
    day_offset = random.randint(0, days_range)
    dt = FISCAL_YEAR_START + timedelta(days=day_offset)
    # Skew toward weekdays and business hours for the "clean" population.
    while dt.weekday() >= 5:  # push weekend dates to the following Monday
        dt += timedelta(days=1)
    hour = random.randint(8, 18)
    minute = random.randint(0, 59)
    return dt.replace(hour=hour, minute=minute)


def generate_vendor_master():
    rows = []
    for v in VENDORS:
        rows.append({
            "vendor_id": v,
            "vendor_name": f"Vendor {v[-4:]} Supply Co.",
            "bank_account": f"BA{random.randint(10**9, 10**10 - 1)}",
            "address": f"{random.randint(100, 999)} {random.choice(['Main St', 'Industrial Pkwy', 'Commerce Blvd'])}, ON",
        })
    return pd.DataFrame(rows)


def generate_employee_master():
    rows = []
    for e in EMPLOYEES:
        rows.append({
            "employee_id": e,
            "employee_name": f"Employee {e[-4:]}",
            "bank_account": f"BA{random.randint(10**9, 10**10 - 1)}",
            "address": f"{random.randint(100, 999)} {random.choice(['Maple Ave', 'Oak St', 'King St'])}, ON",
        })
    return pd.DataFrame(rows)


def generate_ledger(vendor_df, employee_df):
    planted_anomalies = []
    rows = []
    entry_id = 100000

    # --- Bulk of "clean" transactions -------------------------------------
    for i in range(N_TRANSACTIONS):
        entry_id += 1
        account_code, account_name = random.choice(ACCOUNTS)
        amount = _benford_amount()
        dt = _random_datetime_business_hours()
        is_debit = random.random() > 0.5
        rows.append({
            "entry_id": f"JE{entry_id}",
            "date": dt,
            "account_code": account_code,
            "account_name": account_name,
            "department": random.choice(DEPARTMENTS),
            "vendor_id": random.choice(VENDORS) if random.random() > 0.3 else None,
            "employee_id": random.choice(EMPLOYEES),
            "description": f"{account_name} transaction",
            "debit": round(amount, 2) if is_debit else 0.0,
            "credit": 0.0 if is_debit else round(amount, 2),
        })

    df = pd.DataFrame(rows)

    # --- Planted anomaly 1: out-of-balance journal entry -------------------
    idx = 10
    df.loc[idx, "debit"] = 15000.00
    df.loc[idx, "credit"] = 14000.00  # does not net to zero
    planted_anomalies.append(f"Out-of-balance entry: {df.loc[idx, 'entry_id']} (debit 15000.00 vs credit 14000.00)")

    # --- Planted anomaly 2: round-dollar transaction ------------------------
    idx = 25
    df.loc[idx, "debit"] = 50000.00
    df.loc[idx, "credit"] = 0.0
    df.loc[idx, "description"] = "Manual adjustment - year end"
    planted_anomalies.append(f"Round-number transaction: {df.loc[idx, 'entry_id']} ($50,000.00)")

    # --- Planted anomaly 3: off-hours / weekend posting ---------------------
    idx = 40
    weekend_dt = datetime(2025, 6, 7, 2, 30)  # Saturday, 2:30 AM
    df.loc[idx, "date"] = weekend_dt
    planted_anomalies.append(f"Off-hours/weekend posting: {df.loc[idx, 'entry_id']} ({weekend_dt})")

    # --- Planted anomaly 4: duplicate payment to same vendor within 24h -----
    dup_vendor = VENDORS[5]
    dup_amount = 8342.17
    dup_dt = datetime(2025, 3, 14, 10, 0)
    idx_a, idx_b = 60, 61
    for idx, hour_offset in [(idx_a, 0), (idx_b, 5)]:
        df.loc[idx, "vendor_id"] = dup_vendor
        df.loc[idx, "debit"] = dup_amount
        df.loc[idx, "credit"] = 0.0
        df.loc[idx, "date"] = dup_dt + timedelta(hours=hour_offset)
        df.loc[idx, "account_code"] = "2000"
        df.loc[idx, "account_name"] = "Accounts Payable"
    planted_anomalies.append(
        f"Duplicate payment: {df.loc[idx_a, 'entry_id']} & {df.loc[idx_b, 'entry_id']} "
        f"to {dup_vendor} for ${dup_amount} within {5}h"
    )

    # --- Planted anomaly 5: split invoice just under approval limit ---------
    split_vendor = VENDORS[10]
    split_dt = datetime(2025, 8, 4, 14, 0)
    idx_a, idx_b = 75, 76
    for idx, amt, hour_offset in [(idx_a, 9800.00, 0), (idx_b, 9600.00, 3)]:
        df.loc[idx, "vendor_id"] = split_vendor
        df.loc[idx, "debit"] = amt
        df.loc[idx, "credit"] = 0.0
        df.loc[idx, "date"] = split_dt + timedelta(hours=hour_offset)
        df.loc[idx, "account_code"] = "6300"
        df.loc[idx, "account_name"] = "Professional Fees"
    planted_anomalies.append(
        f"Split invoice near approval limit: {df.loc[idx_a, 'entry_id']} (${9800.00}) & "
        f"{df.loc[idx_b, 'entry_id']} (${9600.00}) to {split_vendor}"
    )

    # --- Planted anomaly 6: ghost vendor (employee/vendor detail match) ----
    ghost_employee = employee_df.iloc[0]
    vendor_df.loc[len(vendor_df)] = {
        "vendor_id": "VEND9999",
        "vendor_name": "Quick Consulting Services",
        "bank_account": ghost_employee["bank_account"],  # matches employee bank account
        "address": ghost_employee["address"],
    }
    idx = 90
    df.loc[idx, "vendor_id"] = "VEND9999"
    df.loc[idx, "employee_id"] = ghost_employee["employee_id"]
    df.loc[idx, "debit"] = 4750.00
    df.loc[idx, "credit"] = 0.0
    df.loc[idx, "account_code"] = "6300"
    df.loc[idx, "account_name"] = "Professional Fees"
    planted_anomalies.append(
        f"Ghost vendor: VEND9999 shares bank account/address with {ghost_employee['employee_id']} "
        f"(entry {df.loc[idx, 'entry_id']})"
    )

    # --- Planted anomaly 7: missing/null data --------------------------------
    idx = 105
    df.loc[idx, "account_code"] = None
    df.loc[idx, "account_name"] = None
    planted_anomalies.append(f"Missing account data: {df.loc[idx, 'entry_id']}")

    return df, vendor_df, planted_anomalies


def main():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    employee_df = generate_employee_master()
    vendor_df = generate_vendor_master()
    ledger_df, vendor_df, planted_anomalies = generate_ledger(vendor_df, employee_df)

    ledger_df.to_csv(config.LEDGER_PATH, index=False)
    vendor_df.to_csv(config.VENDOR_MASTER_PATH, index=False)
    employee_df.to_csv(config.EMPLOYEE_MASTER_PATH, index=False)

    print(f"Generated {len(ledger_df)} ledger transactions -> {config.LEDGER_PATH}")
    print(f"Generated {len(vendor_df)} vendor records -> {config.VENDOR_MASTER_PATH}")
    print(f"Generated {len(employee_df)} employee records -> {config.EMPLOYEE_MASTER_PATH}")
    print("\nPlanted anomalies (answer key for validating detection modules):")
    for a in planted_anomalies:
        print(f"  - {a}")


if __name__ == "__main__":
    main()
