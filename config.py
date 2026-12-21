"""
config.py
---------
Central place for all audit thresholds and parameters. Adjust these to tune
sensitivity without touching the logic in the modules themselves.
"""

from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"

LEDGER_PATH = DATA_DIR / "ledger.csv"
VENDOR_MASTER_PATH = DATA_DIR / "vendor_master.csv"
EMPLOYEE_MASTER_PATH = DATA_DIR / "employee_master.csv"

DASHBOARD_OUTPUT_PATH = OUTPUT_DIR / "audit_dashboard.xlsx"
BENFORD_CHART_PATH = OUTPUT_DIR / "benford_analysis.png"
SPEND_TREND_CHART_PATH = OUTPUT_DIR / "spend_trend.png"

# ---------------------------------------------------------------------------
# Phase I — Reconciliation
# ---------------------------------------------------------------------------
# Tolerance for debit/credit imbalance before an entry is flagged (accounts
# for floating point rounding, not a materiality threshold).
BALANCE_TOLERANCE = 0.01

# ---------------------------------------------------------------------------
# Phase II — Benford's Law
# ---------------------------------------------------------------------------
# Mean Absolute Deviation (MAD) conformity bands, per Nigrini (2012):
#   < 0.006          -> Close conformity
#   0.006 - 0.012     -> Acceptable conformity
#   0.012 - 0.015     -> Marginally acceptable conformity
#   > 0.015          -> Nonconformity (flag for follow-up)
BENFORD_MAD_NONCONFORMITY_THRESHOLD = 0.015

# Minimum number of transactions a group (account/department) must have
# before Benford analysis is considered statistically meaningful.
BENFORD_MIN_GROUP_SIZE = 50

# ---------------------------------------------------------------------------
# Phase III — Anomaly & Risk Detection Rules
# ---------------------------------------------------------------------------
# Round-number testing: flag transactions at/above this amount that end in
# this many trailing zeros (e.g., 50000.00 has 4 trailing zeros before the
# decimal).
ROUND_NUMBER_MIN_AMOUNT = 5000.00
ROUND_NUMBER_TRAILING_ZEROS = 3  # e.g., X,000.00

# Off-hours posting window (24-hour clock).
OFF_HOURS_START = 23  # 11:00 PM
OFF_HOURS_END = 4     # 4:00 AM

# Duplicate / split invoice testing.
DUPLICATE_PAYMENT_WINDOW_HOURS = 24
MANAGER_APPROVAL_LIMIT = 10000.00
SPLIT_INVOICE_BAND = 500.00  # flag payments within this $ band just under the limit

# ---------------------------------------------------------------------------
# Phase IV — Reporting
# ---------------------------------------------------------------------------
TOP_N_RISK_TRANSACTIONS = 10
