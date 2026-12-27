#!/usr/bin/env python3
"""Synthetic payment-allocation CLI (stdlib only, no network/subprocess/shell).

Usage:
    python3 allocate.py --input FILE --output DIR

Reads a UTF-8 JSON object with exactly the keys "invoices" and "receipts"
(both arrays), quarantines invalid records and records sharing a repeated
valid-looking primary ID, allocates each receipt FIFO (ordered by
received, receipt_id) against the same customer's unpaid invoices (ordered
by due, invoice_id) without crossing customers, and writes a single
result.json into the output directory. Exit 0 on success; exit 1 with a
stderr message and no changes on any error.
"""

import hashlib
import json
import os
import re
import sys
from datetime import datetime

ID_PATTERN = re.compile(r"[A-Z0-9_-]+")
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")

INVOICE_KEYS = frozenset({"invoice_id", "customer", "due", "amount_cents"})
RECEIPT_KEYS = frozenset({"receipt_id", "customer", "received", "amount_cents"})
ROOT_KEYS = frozenset({"invoices", "receipts"})

DISCLAIMER = (
    "Synthetic demonstration data for software testing only: no real "
    "payments were processed, no ERP or accounting system is connected, "
    "and nothing in this output is financial advice."
)


def fail(message):
    sys.stderr.write("error: " + message + "\n")
    return 1


def parse_args(argv):
    input_path = None
    output_dir = None
    index = 0
    while index < len(argv):
        argument = argv[index]
        if argument in ("--input", "--output"):
            if index + 1 >= len(argv):
                return None, None, "missing value for " + argument
            if argument == "--input":
                input_path = argv[index + 1]
            else:
                output_dir = argv[index + 1]
            index += 2
        elif argument.startswith("--input="):
            input_path = argument.split("=", 1)[1]
            index += 1
        elif argument.startswith("--output="):
            output_dir = argument.split("=", 1)[1]
            index += 1
        else:
            return None, None, "unrecognized argument: " + argument
    if input_path is None:
        return None, None, "missing required option --input FILE"
    if output_dir is None:
        return None, None, "missing required option --output DIR"
    return input_path, output_dir, None


def is_identifier(value):
    return isinstance(value, str) and ID_PATTERN.fullmatch(value) is not None


def is_iso_date(value):
    if not isinstance(value, str) or DATE_PATTERN.fullmatch(value) is None:
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def is_positive_cents(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def scan_records(items, required_keys, id_key, date_key):
    id_counts = {}
    for item in items:
        if isinstance(item, dict):
            candidate = item.get(id_key)
            if is_identifier(candidate):
                id_counts[candidate] = id_counts.get(candidate, 0) + 1
    valid = []
    rejected = []
    for number, item in enumerate(items, start=1):
        if not isinstance(item, dict) or set(item.keys()) != required_keys:
            rejected.append(number)
            continue
        identifier = item[id_key]
        customer = item["customer"]
        date_value = item[date_key]
        amount = item["amount_cents"]
        if (not is_identifier(identifier)
                or not is_identifier(customer)
                or not is_iso_date(date_value)
                or not is_positive_cents(amount)):
            rejected.append(number)
            continue
        if id_counts[identifier] >= 2:
            rejected.append(number)
            continue
        valid.append({"id": identifier, "customer": customer, "date": date_value, "amount": amount})
    return valid, rejected


def allocate(invoices, receipts):
    for invoice in invoices:
        invoice["remaining"] = invoice["amount"]
    invoices_by_customer = {}
    for invoice in invoices:
        invoices_by_customer.setdefault(invoice["customer"], []).append(invoice)
    for group in invoices_by_customer.values():
        group.sort(key=lambda item: (item["date"], item["id"]))
    ordered_receipts = sorted(receipts, key=lambda item: (item["date"], item["id"]))
    allocations = []
    unallocated = {}
    for receipt in ordered_receipts:
        remaining = receipt["amount"]
        for invoice in invoices_by_customer.get(receipt["customer"], []):
            if remaining == 0:
                break
            if invoice["remaining"] == 0:
                continue
            payment = min(remaining, invoice["remaining"])
            allocations.append({"receipt_id": receipt["id"], "invoice_id": invoice["id"], "amount_cents": payment})
            remaining -= payment
            invoice["remaining"] -= payment
        unallocated[receipt["id"]] = remaining
    return allocations, unallocated


def build_result(raw, invoices, receipts, rejected_invoices, rejected_receipts, allocations, unallocated):
    invoice_balances = [
        {"invoice_id": invoice["id"], "open_cents": invoice["remaining"]}
        for invoice in sorted(invoices, key=lambda item: item["id"])
    ]
    receipt_balances = [
        {"receipt_id": receipt["id"], "unallocated_cents": unallocated[receipt["id"]]}
        for receipt in sorted(receipts, key=lambda item: item["id"])
    ]
    totals = {
        "valid_invoice_cents": sum(invoice["amount"] for invoice in invoices),
        "valid_receipt_cents": sum(receipt["amount"] for receipt in receipts),
        "allocated_cents": sum(item["amount_cents"] for item in allocations),
        "open_cents": sum(invoice["remaining"] for invoice in invoices),
        "unallocated_cents": sum(unallocated.values()),
    }
    return {
        "allocations": allocations,
        "invoice_balances": invoice_balances,
        "receipt_balances": receipt_balances,
        "rejected_invoices": rejected_invoices,
        "rejected_receipts": rejected_receipts,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "totals": totals,
        "disclaimer": DISCLAIMER,
    }


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    input_path, output_dir, parse_error = parse_args(argv)
    if parse_error is not None:
        return fail(parse_error)
    try:
        with open(input_path, "rb") as handle:
            raw = handle.read()
    except OSError as exc:
        return fail("cannot read input file %r: %s" % (input_path, exc))
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        return fail("input is not valid UTF-8 JSON: %s" % exc)
    if not isinstance(payload, dict) or set(payload.keys()) != ROOT_KEYS:
        return fail("root JSON must be an object with exactly the keys invoices and receipts")
    invoices_raw = payload["invoices"]
    receipts_raw = payload["receipts"]
    if not isinstance(invoices_raw, list) or not isinstance(receipts_raw, list):
        return fail("keys invoices and receipts must both be arrays")
    invoices, rejected_invoices = scan_records(invoices_raw, INVOICE_KEYS, "invoice_id", "due")
    receipts, rejected_receipts = scan_records(receipts_raw, RECEIPT_KEYS, "receipt_id", "received")
    if os.path.exists(output_dir) and not os.path.isdir(output_dir):
        return fail("output path exists but is not a directory: %s" % output_dir)
    if os.path.isdir(output_dir) and os.listdir(output_dir):
        return fail("output directory is not empty: %s" % output_dir)
    allocations, unallocated = allocate(invoices, receipts)
    result = build_result(raw, invoices, receipts, rejected_invoices, rejected_receipts, allocations, unallocated)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    try:
        os.makedirs(output_dir, exist_ok=True)
        with open(os.path.join(output_dir, "result.json"), "w", encoding="utf-8") as handle:
            handle.write(text)
    except OSError as exc:
        return fail("cannot write result.json into %s: %s" % (output_dir, exc))
    return 0


if __name__ == "__main__":
    try:
        exit_code = main()
    except Exception as exc:
        sys.stderr.write("error: unexpected failure: %s\n" % exc)
        exit_code = 1
    sys.exit(exit_code)
