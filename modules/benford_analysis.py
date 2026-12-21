"""
benford_analysis.py
--------------------
Phase II — Benford's Law Fraud Detector.

Extracts the leading digit of every transaction amount, compares the
observed distribution against the theoretical Benford's Law curve, plots
both, and flags accounts/departments whose distribution deviates
materially (using Nigrini's Mean Absolute Deviation conformity bands).
"""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")  # headless rendering, safe for scripts/servers
import matplotlib.pyplot as plt
import seaborn as sns

import config

BENFORD_EXPECTED = {d: np.log10(1 + 1 / d) for d in range(1, 10)}


def leading_digit(amount):
    """Return the first significant digit of a positive number, or None."""
    amount = abs(amount)
    if amount < 1e-9:
        return None
    while amount < 1:
        amount *= 10
    while amount >= 10:
        amount /= 10
    return int(amount)


def get_transaction_amounts(df):
    """
    Collapse debit/credit into a single 'amount' column (whichever side is
    populated) for digit analysis. Zero-amount rows are excluded.
    """
    amount = df["debit"].fillna(0) + df["credit"].fillna(0)
    out = df.copy()
    out["amount"] = amount
    return out[out["amount"] > 0]


def observed_distribution(amounts):
    """Return a Series of observed first-digit frequencies (proportions), indexed 1-9."""
    digits = amounts.apply(leading_digit).dropna()
    counts = digits.value_counts().reindex(range(1, 10), fill_value=0)
    proportions = counts / counts.sum() if counts.sum() > 0 else counts
    return proportions


def mean_absolute_deviation(observed, expected=None):
    """
    Nigrini's MAD statistic: mean absolute difference between observed and
    expected proportions across the 9 leading digits. Conformity bands:
        < 0.006          Close conformity
        0.006 - 0.012    Acceptable conformity
        0.012 - 0.015    Marginally acceptable conformity
        > 0.015          Nonconformity
    """
    expected = expected or BENFORD_EXPECTED
    expected_series = pd.Series(expected)
    return (observed - expected_series).abs().mean()


def conformity_label(mad):
    if mad < 0.006:
        return "Close conformity"
    if mad < 0.012:
        return "Acceptable conformity"
    if mad < config.BENFORD_MAD_NONCONFORMITY_THRESHOLD:
        return "Marginally acceptable conformity"
    return "Nonconformity"


def analyze_overall(df):
    """Run Benford analysis on the full transaction population."""
    tx = get_transaction_amounts(df)
    observed = observed_distribution(tx["amount"])
    mad = mean_absolute_deviation(observed)
    return {
        "observed": observed,
        "mad": mad,
        "conformity": conformity_label(mad),
        "n": len(tx),
    }


def analyze_by_group(df, group_col):
    """
    Run Benford analysis separately for each value of group_col (e.g.
    'department' or 'account_name'). Groups smaller than
    BENFORD_MIN_GROUP_SIZE are skipped as statistically unreliable.
    Returns a DataFrame with one row per group: n, mad, conformity, flagged.
    """
    tx = get_transaction_amounts(df)
    rows = []
    for group_value, group_df in tx.groupby(group_col):
        if len(group_df) < config.BENFORD_MIN_GROUP_SIZE:
            continue
        observed = observed_distribution(group_df["amount"])
        mad = mean_absolute_deviation(observed)
        rows.append({
            group_col: group_value,
            "n": len(group_df),
            "mad": round(mad, 5),
            "conformity": conformity_label(mad),
            "flagged": mad >= config.BENFORD_MAD_NONCONFORMITY_THRESHOLD,
        })
    result = pd.DataFrame(rows).sort_values("mad", ascending=False).reset_index(drop=True)
    return result


def plot_benford_comparison(observed, title="Benford's Law: Observed vs. Expected", save_path=None):
    """
    Plot observed first-digit frequencies as bars against the theoretical
    Benford curve as a line. Saves to save_path if provided.
    """
    digits = list(range(1, 10))
    expected_values = [BENFORD_EXPECTED[d] for d in digits]
    observed_values = [observed.get(d, 0) for d in digits]

    sns.set_style("whitegrid")
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.bar(digits, observed_values, color="#4C72B0", alpha=0.85, label="Observed")
    ax.plot(digits, expected_values, color="#C44E52", marker="o", linewidth=2, label="Benford's Law (expected)")
    ax.set_xlabel("Leading Digit")
    ax.set_ylabel("Proportion of Transactions")
    ax.set_title(title)
    ax.set_xticks(digits)
    ax.legend()
    fig.tight_layout()

    if save_path:
        fig.savefig(save_path, dpi=150)
    plt.close(fig)
    return fig


if __name__ == "__main__":
    from modules.data_validation import load_ledger, run_reconciliation

    ledger = load_ledger()
    clean, _, _ = run_reconciliation(ledger)

    overall = analyze_overall(clean)
    print(f"Overall population (n={overall['n']}): MAD={overall['mad']:.5f} -> {overall['conformity']}")

    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    plot_benford_comparison(
        overall["observed"],
        title="Benford's Law Analysis — Full Transaction Population",
        save_path=config.BENFORD_CHART_PATH,
    )
    print(f"Chart saved to {config.BENFORD_CHART_PATH}")

    print("\nBy department:")
    by_dept = analyze_by_group(clean, "department")
    print(by_dept.to_string(index=False))

    print("\nBy account:")
    by_account = analyze_by_group(clean, "account_name")
    print(by_account.to_string(index=False))

    flagged = pd.concat([
        by_dept[by_dept["flagged"]].assign(group_type="department").rename(columns={"department": "group_value"}),
        by_account[by_account["flagged"]].assign(group_type="account_name").rename(columns={"account_name": "group_value"}),
    ], ignore_index=True) if not by_dept.empty or not by_account.empty else pd.DataFrame()

    if not flagged.empty:
        print("\nFlagged for nonconformity (follow-up warranted):")
        print(flagged.to_string(index=False))
    else:
        print("\nNo groups flagged for nonconformity at current threshold.")
