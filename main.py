"""
main.py
-------
Smart Auditor — end-to-end CAAT pipeline entry point.

Runs all four phases against the ledger in config.LEDGER_PATH and produces
a formatted Excel audit dashboard. Run with:

    python main.py

If data/ledger.csv doesn't exist yet, generate it first with:

    python data/generate_mock_data.py

To point the pipeline at your own data, edit LEDGER_PATH (and the vendor/
employee master paths) in config.py, matching the same column schema:
entry_id, date, account_code, account_name, department, vendor_id,
employee_id, description, debit, credit.
"""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))

import pandas as pd

import config
from modules.data_validation import load_ledger, run_reconciliation
from modules.benford_analysis import analyze_overall, analyze_by_group, plot_benford_comparison
from modules.anomaly_detection import run_all_tests
from modules.report_generator import generate_dashboard


def main():
    print("=" * 70)
    print("SMART AUDITOR — Automated CAAT Pipeline")
    print("=" * 70)

    if not config.LEDGER_PATH.exists():
        print(f"\nNo ledger found at {config.LEDGER_PATH}.")
        print("Run 'python data/generate_mock_data.py' first, or point")
        print("config.LEDGER_PATH at your own CSV.")
        sys.exit(1)

    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # --- Phase I: Data validation & reconciliation ------------------------
    print("\n[Phase I] Data validation & reconciliation...")
    ledger = load_ledger()
    clean, exceptions, balance_summary = run_reconciliation(ledger)
    print(f"  Loaded {len(ledger)} transactions.")
    print(f"  {len(exceptions)} line-level exceptions found.")
    print(f"  Trial balance: debit ${balance_summary.iloc[0]['total_debit']:,.2f} "
          f"vs credit ${balance_summary.iloc[0]['total_credit']:,.2f} "
          f"({'in balance' if bool(balance_summary.iloc[0]['in_balance']) else 'OUT OF BALANCE'})")
    print(f"  Clean population carried forward: {len(clean)} transactions.")

    # --- Phase II: Benford's Law analysis ----------------------------------
    print("\n[Phase II] Benford's Law digital-frequency analysis...")
    overall = analyze_overall(clean)
    print(f"  Overall MAD={overall['mad']:.5f} -> {overall['conformity']}")
    plot_benford_comparison(
        overall["observed"],
        title="Benford's Law Analysis — Full Transaction Population",
        save_path=config.BENFORD_CHART_PATH,
    )
    print(f"  Chart saved to {config.BENFORD_CHART_PATH}")

    by_dept = analyze_by_group(clean, "department")
    flagged_depts = by_dept[by_dept["flagged"]] if not by_dept.empty else by_dept
    if not flagged_depts.empty:
        print(f"  {len(flagged_depts)} department(s) flagged for digit-distribution nonconformity:")
        for _, r in flagged_depts.iterrows():
            print(f"    - {r['department']}: MAD={r['mad']:.5f}")
    else:
        print("  No departments flagged for nonconformity at current threshold.")

    # --- Phase III: Anomaly & risk detection rules -------------------------
    print("\n[Phase III] Anomaly & risk detection rules...")
    vendor_df = pd.read_csv(config.VENDOR_MASTER_PATH)
    employee_df = pd.read_csv(config.EMPLOYEE_MASTER_PATH)
    findings, ghost_matches = run_all_tests(clean, vendor_df, employee_df)
    print(f"  {len(findings)} risk findings across all rules.")
    if not findings.empty:
        for test_name, count in findings["test"].value_counts().items():
            print(f"    - {test_name}: {count}")

    # --- Phase IV: Executive Excel dashboard --------------------------------
    print("\n[Phase IV] Generating executive audit dashboard...")
    dashboard_path = generate_dashboard(clean, exceptions, balance_summary, findings, ghost_matches)
    print(f"  Dashboard written to {dashboard_path}")

    print("\n" + "=" * 70)
    print("Pipeline complete.")
    print("=" * 70)


if __name__ == "__main__":
    main()
