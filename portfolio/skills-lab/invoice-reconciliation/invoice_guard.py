#!/usr/bin/env python3
"""Synthetic offline purchase/receipt/invoice reconciliation CLI (stdlib only).

Inputs (exact UTF-8-sig CSV headers):
  po.csv       po_line,supplier,sku,ordered_qty,unit_cents
  receipts.csv receipt_id,po_line,accepted_qty
  invoices.csv invoice_line,supplier,po_line,qty,unit_cents

Outputs (written only after all validation succeeds):
  invoice_actions.csv, po_ledger.csv, audit.json

Synthetic training workflow: generated sample data only, no real payments,
no ERP/accounting integration, no network access, no shell or subprocesses.
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter

ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
INT_PATTERN = re.compile(r"0|[1-9][0-9]*")
MAX_INT = 1000000

PO_FILE = "po.csv"
RECEIPT_FILE = "receipts.csv"
INVOICE_FILE = "invoices.csv"

PO_HEADER = ["po_line", "supplier", "sku", "ordered_qty", "unit_cents"]
RECEIPT_HEADER = ["receipt_id", "po_line", "accepted_qty"]
INVOICE_HEADER = ["invoice_line", "supplier", "po_line", "qty", "unit_cents"]

ACTION_HEADER = ["invoice_line", "supplier", "po_line", "qty", "unit_cents",
                 "approved_qty", "approved_cents", "status"]
LEDGER_HEADER = ["po_line", "supplier", "sku", "ordered_qty", "accepted_qty",
                 "eligible_qty", "approved_qty", "remaining_qty"]

DISCLAIMER = (
    "Synthetic offline reconciliation workflow for training use only: every "
    "record is generated sample data, not a real purchase, receipt or invoice; "
    "no payment is executed, no ERP or accounting system is touched, and no "
    "network, shell or subprocess access is used."
)


class CliError(Exception):
    """Fatal, fail-closed error reported on stderr with exit code 1."""


def is_id(value):
    return bool(ID_PATTERN.fullmatch(value))


def parse_int(value, positive_only=False):
    if not INT_PATTERN.fullmatch(value):
        return None
    number = int(value)
    if number > MAX_INT:
        return None
    if positive_only and number <= 0:
        return None
    return number


def trimmed_key(row):
    return row[0].strip() if row else ""


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_table(path, name, header):
    if not os.path.isfile(path):
        raise CliError("missing input file: %s" % name)
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    if not rows or rows[0] != header:
        raise CliError("%s: header must be exactly %s" % (name, ",".join(header)))
    return rows[1:]


def validate_po(rows):
    duplicates = Counter(trimmed_key(row) for row in rows)
    valid = {}
    rejected = []
    for index, row in enumerate(rows, 1):
        if duplicates[trimmed_key(row)] > 1:
            rejected.append(index)
            continue
        if len(row) != len(PO_HEADER):
            rejected.append(index)
            continue
        po_line, supplier, sku, ordered_qty, unit_cents = row
        if not is_id(po_line) or not supplier or not sku:
            rejected.append(index)
            continue
        qty = parse_int(ordered_qty, positive_only=True)
        cents = parse_int(unit_cents)
        if qty is None or cents is None:
            rejected.append(index)
            continue
        valid[po_line] = {
            "supplier": supplier,
            "sku": sku,
            "ordered_qty": qty,
            "unit_cents": cents,
        }
    return valid, rejected


def validate_receipts(rows, valid_po):
    duplicates = Counter(trimmed_key(row) for row in rows)
    accepted = Counter()
    rejected = []
    for index, row in enumerate(rows, 1):
        if duplicates[trimmed_key(row)] > 1:
            rejected.append(index)
            continue
        if len(row) != len(RECEIPT_HEADER):
            rejected.append(index)
            continue
        receipt_id, po_line, accepted_qty = row
        if not is_id(receipt_id) or not is_id(po_line):
            rejected.append(index)
            continue
        qty = parse_int(accepted_qty)
        if qty is None:
            rejected.append(index)
            continue
        if po_line not in valid_po:
            rejected.append(index)
            continue
        accepted[po_line] += qty
    return accepted, rejected


def validate_invoices(rows):
    duplicates = Counter(trimmed_key(row) for row in rows)
    valid = []
    rejected = []
    for index, row in enumerate(rows, 1):
        if duplicates[trimmed_key(row)] > 1:
            rejected.append(index)
            continue
        if len(row) != len(INVOICE_HEADER):
            rejected.append(index)
            continue
        invoice_line, supplier, po_line, qty_text, cents_text = row
        if not is_id(invoice_line) or not is_id(po_line) or not supplier:
            rejected.append(index)
            continue
        qty = parse_int(qty_text, positive_only=True)
        cents = parse_int(cents_text)
        if qty is None or cents is None:
            rejected.append(index)
            continue
        valid.append({
            "invoice_line": invoice_line,
            "supplier": supplier,
            "po_line": po_line,
            "qty": qty,
            "unit_cents": cents,
        })
    valid.sort(key=lambda item: item["invoice_line"])
    return valid, rejected


def reconcile(valid_po, accepted, invoices):
    ledger = {}
    for po_line in sorted(valid_po):
        po = valid_po[po_line]
        accepted_qty = accepted.get(po_line, 0)
        eligible_qty = min(po["ordered_qty"], accepted_qty)
        ledger[po_line] = {
            "supplier": po["supplier"],
            "sku": po["sku"],
            "ordered_qty": po["ordered_qty"],
            "accepted_qty": accepted_qty,
            "eligible_qty": eligible_qty,
            "approved_qty": 0,
            "remaining_qty": eligible_qty,
        }

    actions = []
    for invoice in invoices:
        po = valid_po.get(invoice["po_line"])
        approved_qty = 0
        if po is None:
            status = "unknown_po"
        elif invoice["supplier"] != po["supplier"]:
            status = "supplier_mismatch"
        elif invoice["unit_cents"] != po["unit_cents"]:
            status = "price_mismatch"
        elif invoice["qty"] > ledger[invoice["po_line"]]["remaining_qty"]:
            status = "over_receipt"
        else:
            status = "approved"
            approved_qty = invoice["qty"]
            ledger[invoice["po_line"]]["approved_qty"] += approved_qty
            ledger[invoice["po_line"]]["remaining_qty"] -= approved_qty
        actions.append([
            invoice["invoice_line"],
            invoice["supplier"],
            invoice["po_line"],
            invoice["qty"],
            invoice["unit_cents"],
            approved_qty,
            approved_qty * invoice["unit_cents"],
            status,
        ])
    return actions, ledger


def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def check_output_dir(output_dir):
    if os.path.islink(output_dir):
        raise CliError("output path must not be a symlink: %s" % output_dir)
    if os.path.exists(output_dir):
        if not os.path.isdir(output_dir):
            raise CliError("output path is not a directory: %s" % output_dir)
        if os.listdir(output_dir):
            raise CliError("output directory must be empty or absent: %s" % output_dir)


def run(input_dir, output_dir):
    if not os.path.isdir(input_dir):
        raise CliError("input directory not found or not a directory: %s" % input_dir)
    if os.path.abspath(output_dir) == os.path.abspath(input_dir):
        raise CliError("output directory must differ from input directory")
    check_output_dir(output_dir)

    paths = {
        PO_FILE: os.path.join(input_dir, PO_FILE),
        RECEIPT_FILE: os.path.join(input_dir, RECEIPT_FILE),
        INVOICE_FILE: os.path.join(input_dir, INVOICE_FILE),
    }
    for name, path in paths.items():
        if not os.path.isfile(path):
            raise CliError("missing input file: %s" % name)

    source_sha256 = {name: sha256_file(path) for name, path in paths.items()}

    po_rows = read_table(paths[PO_FILE], PO_FILE, PO_HEADER)
    receipt_rows = read_table(paths[RECEIPT_FILE], RECEIPT_FILE, RECEIPT_HEADER)
    invoice_rows = read_table(paths[INVOICE_FILE], INVOICE_FILE, INVOICE_HEADER)

    valid_po, rejected_po = validate_po(po_rows)
    accepted, rejected_receipts = validate_receipts(receipt_rows, valid_po)
    invoices, rejected_invoices = validate_invoices(invoice_rows)
    actions, ledger = reconcile(valid_po, accepted, invoices)

    action_rows = actions
    ledger_rows = [
        [
            po_line,
            entry["supplier"],
            entry["sku"],
            entry["ordered_qty"],
            entry["accepted_qty"],
            entry["eligible_qty"],
            entry["approved_qty"],
            entry["remaining_qty"],
        ]
        for po_line, entry in sorted(ledger.items())
    ]
    audit = {
        "rejected_po_rows": rejected_po,
        "rejected_receipt_rows": rejected_receipts,
        "rejected_invoice_rows": rejected_invoices,
        "source_sha256": source_sha256,
        "disclaimer": DISCLAIMER,
    }

    os.makedirs(output_dir, exist_ok=True)
    write_csv(os.path.join(output_dir, "invoice_actions.csv"), ACTION_HEADER, action_rows)
    write_csv(os.path.join(output_dir, "po_ledger.csv"), LEDGER_HEADER, ledger_rows)
    with open(os.path.join(output_dir, "audit.json"), "w", encoding="utf-8", newline="") as handle:
        handle.write(json.dumps(audit, indent=2, ensure_ascii=False) + "\n")

    print("synthetic reconciliation complete: %d valid PO, %d invoice actions, "
          "%d rejected rows (po=%d, receipts=%d, invoices=%d)"
          % (len(valid_po), len(action_rows),
             len(rejected_po) + len(rejected_receipts) + len(rejected_invoices),
             len(rejected_po), len(rejected_receipts), len(rejected_invoices)))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Synthetic offline purchase/receipt/invoice reconciliation (no payments, no ERP, no network).")
    parser.add_argument("--input", required=True, help="input directory containing po.csv, receipts.csv, invoices.csv")
    parser.add_argument("--output", required=True, help="empty or absent output directory")
    args = parser.parse_args(argv)
    try:
        run(args.input, args.output)
    except CliError as error:
        print("error: %s" % error, file=sys.stderr)
        return 1
    except OSError as error:
        print("error: %s" % error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
