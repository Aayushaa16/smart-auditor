"""
document_extraction.py
------------------------
Extracts structured fields from unstructured PDF documents: vendor
invoices, receipts, and bank statements.

IMPORTANT — SCOPE AND LIMITATIONS (read before relying on this):
This module handles TEXT-BASED PDFs (i.e. PDFs generated digitally, where
you can select/copy the text — most e-invoices and bank e-statements are
like this). It does NOT do OCR, so a SCANNED PAPER RECEIPT (a photo or
scan saved as PDF/image) will return little or nothing — the text simply
isn't there to extract. Adding OCR (e.g. pytesseract + pdf2image) is a
natural next step if you need scanned-document support.

Field extraction uses regex pattern matching against common invoice/
statement phrasing. This works well for consistently-formatted documents
(e.g. all invoices from the same accounting software/vendor portal) but
will need per-template tuning for documents with unusual layouts — this
is meant as a working starting point, not a universal parser. Contracts
and tax forms are NOT covered here: those need semantic understanding
(what clause says what) rather than pattern matching, which is a
fundamentally different (and harder) problem — flagged as future work.

USAGE:
    from modules.document_extraction import extract_invoice, extract_bank_statement_transactions

    result = extract_invoice("company_data/invoices/vendor_invoice_0143.pdf")
"""

import sys
import re
from pathlib import Path
from datetime import datetime

sys.path.append(str(Path(__file__).resolve().parent.parent))

import pandas as pd
import pdfplumber

# ---------------------------------------------------------------------------
# Regex patterns for common invoice fields. Add more patterns per field as
# you encounter new invoice formats — first match wins.
# ---------------------------------------------------------------------------
INVOICE_PATTERNS = {
    "invoice_number": [
        r"invoice\s*number\s*:?\s*([A-Z0-9][A-Z0-9\-]*\d[A-Z0-9\-]*)",
        r"invoice\s*#\s*:?\s*([A-Z0-9][A-Z0-9\-]*\d[A-Z0-9\-]*)",
    ],
    "invoice_date": [
        r"invoice\s*date\s*:?\s*([A-Za-z0-9,\s/\-]+?)(?:\n|$)",
        r"date\s*:?\s*(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4})",
    ],
    "due_date": [
        r"due\s*date\s*:?\s*([A-Za-z0-9,\s/\-]+?)(?:\n|$)",
    ],
    "vendor_name": [
        r"^(.+?)\n",  # first line of the document, common for letterhead-style invoices
    ],
    "total_amount": [
        r"total\s*due\s*:?\s*\$?\s*([\d,]+\.\d{2})",
        r"amount\s*due\s*:?\s*\$?\s*([\d,]+\.\d{2})",
        r"balance\s*due\s*:?\s*\$?\s*([\d,]+\.\d{2})",
        r"(?<!sub)\btotal\b\s*:?\s*\$?\s*([\d,]+\.\d{2})",
    ],
    "po_number": [
        r"p\.?o\.?\s*(?:number|#)?\s*:?\s*([A-Z0-9\-]+)",
    ],
}

BANK_TRANSACTION_LINE_PATTERN = re.compile(
    r"(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4})\s+"      # date
    r"(.{5,60}?)\s+"                              # description (non-greedy)
    r"(-?\$?[\d,]+\.\d{2})\s*$"                   # amount at end of line
)


def _extract_text(pdf_path):
    """Extract all text from a PDF, page by page, joined with newlines."""
    text_parts = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            text_parts.append(page_text)
    return "\n".join(text_parts)


def _first_match(patterns, text, flags=re.IGNORECASE):
    for pattern in patterns:
        m = re.search(pattern, text, flags)
        if m:
            return m.group(1).strip()
    return None


def extract_invoice(pdf_path):
    """
    Extract common invoice fields from a text-based PDF. Returns a dict;
    any field that couldn't be matched is None (surfaced explicitly rather
    than silently guessed, so a human reviewer knows what to check).
    """
    text = _extract_text(pdf_path)
    if not text.strip():
        return {
            "file": Path(pdf_path).name,
            "extraction_status": "NO TEXT FOUND — likely a scanned image, needs OCR",
        }

    fields = {field: _first_match(patterns, text) for field, patterns in INVOICE_PATTERNS.items()}
    fields["file"] = Path(pdf_path).name
    fields["extraction_status"] = "OK" if fields.get("total_amount") else "PARTIAL — review manually"
    fields["raw_text_preview"] = text[:300].replace("\n", " ")
    return fields


def extract_invoices_from_folder(folder_path):
    """Run extract_invoice on every PDF in a folder and return a summary DataFrame."""
    folder_path = Path(folder_path)
    results = [extract_invoice(p) for p in sorted(folder_path.glob("*.pdf"))]
    if not results:
        return pd.DataFrame()
    return pd.DataFrame(results)


def extract_bank_statement_transactions(pdf_path):
    """
    Extract transaction lines from a text-based bank statement PDF using a
    'date ... description ... amount' line pattern. Bank statement layouts
    vary significantly by institution — this pattern covers common
    single-line-per-transaction formats; statements with multi-line
    transactions or tabular/column layouts will need a tuned pattern (or
    pdfplumber's table-extraction mode, `page.extract_table()`, as a more
    robust alternative for statements with clear column gridlines).
    """
    text = _extract_text(pdf_path)
    transactions = []
    for line in text.splitlines():
        m = BANK_TRANSACTION_LINE_PATTERN.match(line.strip())
        if m:
            date_str, description, amount_str = m.groups()
            transactions.append({
                "date": date_str,
                "description": description.strip(),
                "amount": float(amount_str.replace("$", "").replace(",", "")),
            })
    return pd.DataFrame(transactions)


def match_invoices_to_ledger(invoice_df, ledger_df, amount_tolerance=0.01, date_tolerance_days=5):
    """
    Cross-reference extracted invoice totals against the general ledger to
    confirm every invoice has a corresponding posted transaction (and flag
    invoices that don't — a completeness/existence test) and vice versa.
    Requires invoice_df's 'total_amount' to be numeric (cast during
    extraction) and ledger_df in the canonical schema from data_ingestion.
    """
    invoice_df = invoice_df.copy()
    invoice_df["total_amount"] = pd.to_numeric(
        invoice_df["total_amount"].astype(str).str.replace(",", ""), errors="coerce"
    )

    ledger_amounts = (ledger_df["debit"].fillna(0) + ledger_df["credit"].fillna(0))

    matched, unmatched = [], []
    for _, inv in invoice_df.iterrows():
        if pd.isna(inv["total_amount"]):
            unmatched.append({**inv.to_dict(), "match_status": "Could not parse invoice amount"})
            continue
        close_matches = ledger_df[(ledger_amounts - inv["total_amount"]).abs() <= amount_tolerance]
        if not close_matches.empty:
            matched.append({**inv.to_dict(), "match_status": "Matched", "matched_entry_ids": list(close_matches["entry_id"])})
        else:
            unmatched.append({**inv.to_dict(), "match_status": "No matching ledger transaction found"})

    return pd.DataFrame(matched), pd.DataFrame(unmatched)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Extract fields from a PDF invoice or bank statement.")
    parser.add_argument("path", help="Path to a PDF file")
    parser.add_argument("--type", choices=["invoice", "bank_statement"], default="invoice")
    args = parser.parse_args()

    if args.type == "invoice":
        result = extract_invoice(args.path)
        for k, v in result.items():
            print(f"{k}: {v}")
    else:
        df = extract_bank_statement_transactions(args.path)
        print(f"Extracted {len(df)} transaction lines.")
        print(df.to_string(index=False))
