#!/usr/bin/env python3
"""Синтетическое демо: распределение поступивших оплат по открытым счетам клиента (FIFO)."""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys

ID_PATTERN = re.compile(r"[A-Z0-9_-]+")
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
INVOICE_FIELDS = {"invoice_id", "customer", "due", "amount_cents"}
RECEIPT_FIELDS = {"receipt_id", "customer", "received", "amount_cents"}
DISCLAIMER = (
    "Синтетическое демонстрационное задание: все данные вымышлены; "
    "вывод не является финансовой рекомендацией и не связан с реальными платежами, ERP или бухгалтерией."
)


def fail(message):
    sys.stderr.write("error: " + message + "\n")
    sys.exit(1)


def parse_date(text):
    if not isinstance(text, str) or not DATE_PATTERN.fullmatch(text):
        return None
    try:
        return datetime.date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        return None


def validate_rows(rows, fields, id_field, date_field):
    valid = []
    rejected = []
    id_counts = {}
    for row in rows:
        if isinstance(row, dict):
            value = row.get(id_field)
            if isinstance(value, str) and ID_PATTERN.fullmatch(value):
                id_counts[value] = id_counts.get(value, 0) + 1
    for index, row in enumerate(rows):
        number = index + 1
        primary = None
        if isinstance(row, dict):
            value = row.get(id_field)
            if isinstance(value, str) and ID_PATTERN.fullmatch(value):
                primary = value
        if primary is not None and id_counts[primary] >= 2:
            rejected.append(number)
            continue
        if not isinstance(row, dict) or set(row) != fields:
            rejected.append(number)
            continue
        customer = row["customer"]
        if not isinstance(customer, str) or not ID_PATTERN.fullmatch(customer):
            rejected.append(number)
            continue
        due = parse_date(row[date_field])
        if due is None:
            rejected.append(number)
            continue
        amount = row["amount_cents"]
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            rejected.append(number)
            continue
        valid.append({"id": row[id_field], "customer": customer, "date": due, "amount": amount})
    return valid, rejected


def main():
    parser = argparse.ArgumentParser(description="Синтетическое FIFO-распределение оплат по счетам.")
    parser.add_argument("--input", required=True, help="путь к входному JSON")
    parser.add_argument("--output", required=True, help="путь к каталогу выхода")
    args = parser.parse_args()

    try:
        with open(args.input, "rb") as handle:
            raw = handle.read()
    except OSError:
        fail("входной файл отсутствует или не читается")

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        fail("вход не является корректным UTF-8")

    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        fail("вход не является корректным JSON")

    if not isinstance(payload, dict) or set(payload) != {"invoices", "receipts"}:
        fail("корневой JSON должен быть объектом с точными ключами invoices и receipts")
    invoices_rows = payload["invoices"]
    receipts_rows = payload["receipts"]
    if not isinstance(invoices_rows, list) or not isinstance(receipts_rows, list):
        fail("invoices и receipts должны быть массивами")

    if os.path.exists(args.output):
        if not os.path.isdir(args.output):
            fail("каталог выхода существует, но не является каталогом")
        if os.listdir(args.output):
            fail("каталог выхода непустой")

    valid_invoices, rejected_invoices = validate_rows(invoices_rows, INVOICE_FIELDS, "invoice_id", "due")
    valid_receipts, rejected_receipts = validate_rows(receipts_rows, RECEIPT_FIELDS, "receipt_id", "received")

    invoices_by_customer = {}
    for invoice in valid_invoices:
        invoices_by_customer.setdefault(invoice["customer"], []).append(invoice)
    for bucket in invoices_by_customer.values():
        bucket.sort(key=lambda item: (item["date"], item["id"]))

    receipts_sorted = sorted(valid_receipts, key=lambda item: (item["date"], item["id"]))

    open_by_invoice = {invoice["id"]: invoice["amount"] for invoice in valid_invoices}
    remaining_by_receipt = {receipt["id"]: receipt["amount"] for receipt in valid_receipts}
    allocations = []
    for receipt in receipts_sorted:
        remaining = remaining_by_receipt[receipt["id"]]
        for invoice in invoices_by_customer.get(receipt["customer"], []):
            if remaining == 0:
                break
            open_value = open_by_invoice[invoice["id"]]
            if open_value == 0:
                continue
            take = min(remaining, open_value)
            allocations.append({"receipt_id": receipt["id"], "invoice_id": invoice["id"], "amount_cents": take})
            open_by_invoice[invoice["id"]] = open_value - take
            remaining -= take
        remaining_by_receipt[receipt["id"]] = remaining

    invoice_balances = [
        {"invoice_id": invoice["id"], "open_cents": open_by_invoice[invoice["id"]]}
        for invoice in sorted(valid_invoices, key=lambda item: item["id"])
    ]
    receipt_balances = [
        {"receipt_id": receipt["id"], "unallocated_cents": remaining_by_receipt[receipt["id"]]}
        for receipt in sorted(valid_receipts, key=lambda item: item["id"])
    ]

    result = {
        "allocations": allocations,
        "invoice_balances": invoice_balances,
        "receipt_balances": receipt_balances,
        "rejected_invoices": rejected_invoices,
        "rejected_receipts": rejected_receipts,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "totals": {
            "valid_invoice_cents": sum(invoice["amount"] for invoice in valid_invoices),
            "valid_receipt_cents": sum(receipt["amount"] for receipt in valid_receipts),
            "allocated_cents": sum(item["amount_cents"] for item in allocations),
            "open_cents": sum(item["open_cents"] for item in invoice_balances),
            "unallocated_cents": sum(item["unallocated_cents"] for item in receipt_balances),
        },
        "disclaimer": DISCLAIMER,
    }

    try:
        os.makedirs(args.output, exist_ok=True)
        with open(os.path.join(args.output, "result.json"), "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except OSError:
        fail("не удалось записать result.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
