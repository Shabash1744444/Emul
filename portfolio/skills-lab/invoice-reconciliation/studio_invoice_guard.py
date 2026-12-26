import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
NUM = re.compile(r"0|[1-9][0-9]*")
LIMIT = 1000000
HEADERS = {
    "po.csv": ["po_line", "supplier", "sku", "ordered_qty", "unit_cents"],
    "receipts.csv": ["receipt_id", "po_line", "accepted_qty"],
    "invoices.csv": ["invoice_line", "supplier", "po_line", "qty", "unit_cents"],
}


def read(name, folder):
    raw = open(os.path.join(folder, name), "rb").read()
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    if not rows or rows[0] != HEADERS[name]:
        raise ValueError(name + ": bad header, expected " + ",".join(HEADERS[name]))
    return rows[1:], hashlib.sha256(raw).hexdigest()


def integer(text):
    if NUM.fullmatch(text) and int(text) <= LIMIT:
        return int(text)
    return None


def duplicates(rows, column):
    counts = {}
    for row in rows:
        if len(row) > column:
            key = row[column].strip()
            counts[key] = counts.get(key, 0) + 1
    return {key for key, count in counts.items() if count > 1}


def load_po(folder):
    rows, digest = read("po.csv", folder)
    dup = duplicates(rows, 0)
    valid, bad = {}, []
    for index, row in enumerate(rows, 1):
        entry = None
        if len(row) == 5 and row[0].strip() not in dup and ID.fullmatch(row[0]):
            ordered = integer(row[3])
            price = integer(row[4])
            if ordered is not None and ordered > 0 and price is not None:
                entry = {"supplier": row[1], "sku": row[2], "ordered": ordered, "price": price, "accepted": 0, "approved": 0}
        if entry is None:
            bad.append(index)
        else:
            valid[row[0]] = entry
    return valid, bad, digest


def load_receipts(folder, valid):
    rows, digest = read("receipts.csv", folder)
    dup = duplicates(rows, 0)
    bad = []
    for index, row in enumerate(rows, 1):
        qty = integer(row[2]) if len(row) == 3 else None
        if len(row) == 3 and row[0].strip() not in dup and ID.fullmatch(row[0]) and ID.fullmatch(row[1]) and qty is not None and row[1] in valid:
            valid[row[1]]["accepted"] += qty
        else:
            bad.append(index)
    return bad, digest


def load_invoices(folder):
    rows, digest = read("invoices.csv", folder)
    dup = duplicates(rows, 0)
    valid, bad = [], []
    for index, row in enumerate(rows, 1):
        entry = None
        if len(row) == 5 and row[0].strip() not in dup and ID.fullmatch(row[0]) and ID.fullmatch(row[2]):
            qty = integer(row[3])
            price = integer(row[4])
            if qty is not None and qty > 0 and price is not None:
                entry = {"line": row[0], "supplier": row[1], "po": row[2], "qty": qty, "price": price}
        if entry is None:
            bad.append(index)
        else:
            valid.append(entry)
    return valid, bad, digest


def reconcile(valid, invoices):
    actions = []
    for item in sorted(invoices, key=lambda row: row["line"]):
        po = valid.get(item["po"])
        approved = 0
        if po is None:
            status = "unknown_po"
        elif item["supplier"] != po["supplier"]:
            status = "supplier_mismatch"
        elif item["price"] != po["price"]:
            status = "price_mismatch"
        elif item["qty"] > po["eligible"] - po["approved"]:
            status = "over_receipt"
        else:
            status = "approved"
            approved = item["qty"]
            po["approved"] += approved
        actions.append([item["line"], item["supplier"], item["po"], item["qty"], item["price"], approved, approved * item["price"], status])
    return actions


def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    source = os.path.abspath(args.input)
    target = os.path.abspath(args.output)
    try:
        if not os.path.isdir(source):
            raise ValueError("input directory not found")
        if os.path.realpath(source) == os.path.realpath(target):
            raise ValueError("output must differ from input")
        if os.path.islink(args.output):
            raise ValueError("output symlink refused")
        if os.path.exists(target) and (not os.path.isdir(target) or os.listdir(target)):
            raise ValueError("output directory must be absent or empty")
        po, bad_po, sha_po = load_po(source)
        bad_rc, sha_rc = load_receipts(source, po)
        for entry in po.values():
            entry["eligible"] = min(entry["ordered"], entry["accepted"])
        invoices, bad_iv, sha_iv = load_invoices(source)
        actions = reconcile(po, invoices)
        ledger = [[line, entry["supplier"], entry["sku"], entry["ordered"], entry["accepted"], entry["eligible"], entry["approved"], entry["eligible"] - entry["approved"]] for line, entry in sorted(po.items())]
        os.makedirs(target, exist_ok=True)
        write_csv(os.path.join(target, "invoice_actions.csv"), ["invoice_line", "supplier", "po_line", "qty", "unit_cents", "approved_qty", "approved_cents", "status"], actions)
        write_csv(os.path.join(target, "po_ledger.csv"), ["po_line", "supplier", "sku", "ordered_qty", "accepted_qty", "eligible_qty", "approved_qty", "remaining_qty"], ledger)
        audit = {"rejected_po_rows": bad_po, "rejected_receipt_rows": bad_rc, "rejected_invoice_rows": bad_iv,
                 "source_sha256": {"po.csv": sha_po, "receipts.csv": sha_rc, "invoices.csv": sha_iv},
                 "disclaimer": "Synthetic training workflow: no real purchases, payments, ERP or network."}
        with open(os.path.join(target, "audit.json"), "w", encoding="utf-8") as handle:
            json.dump(audit, handle, indent=2)
            handle.write("\n")
    except (OSError, ValueError, csv.Error) as error:
        print("error: " + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
