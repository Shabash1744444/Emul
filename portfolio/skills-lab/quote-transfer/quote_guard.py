#!/usr/bin/env python3
"""Synthetic commercial offer check (not real sales / not ERP). Stdlib only."""
import argparse
import csv
import hashlib
import json
import os
import re
import sys

CATALOG_HEADER = ["sku", "unit_cost_cents", "min_margin_bp", "active"]
QUOTES_HEADER = ["quote_line", "sku", "qty", "list_unit_cents", "discount_bp"]
ID_RE = re.compile(r"[A-Z0-9_-]+")
NUM_RE = re.compile(r"(0|[1-9][0-9]*)")

DISCLAIMER = ("Synthetic commercial offer validation. "
              "No real sales, payments, or ERP data.")


def die(message):
    sys.stderr.write(message + "\n")
    sys.exit(1)


def is_id(value):
    return ID_RE.fullmatch(value) is not None


def is_canonical_int(value):
    return NUM_RE.fullmatch(value) is not None


def read_csv_file(path, expected_header):
    """Return (header_ok, rows, raw_bytes) or raise. rows are raw body rows."""
    with open(path, "rb") as fh:
        raw = fh.read()
    text = raw.decode("utf-8-sig")
    reader = csv.reader(text.splitlines())
    rows = list(reader)
    if not rows or rows[0] != expected_header:
        return False, [], raw
    return True, rows[1:], raw


def catalog_validate(rows):
    """Return (lookup, rejected_lines). lookup: sku -> (cost, min_margin_bp, active)."""
    id_counts = {}
    for row in rows:
        if row and is_id(row[0]):
            id_counts[row[0]] = id_counts.get(row[0], 0) + 1

    lookup = {}
    rejected = []
    for lineno, row in enumerate(rows, start=1):
        sku = row[0] if row else ""
        if not row or len(row) != len(CATALOG_HEADER):
            rejected.append(lineno)
            continue
        if not is_id(sku) or id_counts.get(sku, 0) > 1:
            rejected.append(lineno)
            continue
        cost_s, margin_s, active_s = row[1], row[2], row[3]
        if (not is_canonical_int(cost_s) or not is_canonical_int(margin_s)
                or active_s not in ("0", "1")):
            rejected.append(lineno)
            continue
        min_margin_bp = int(margin_s)
        if min_margin_bp >= 10000:
            rejected.append(lineno)
            continue
        lookup[sku] = (int(cost_s), min_margin_bp, active_s == "1")
    return lookup, rejected


def quotes_validate(rows):
    """Return (kept, rejected_lines). kept: list of dicts for valid rows."""
    id_counts = {}
    for row in rows:
        if row and is_id(row[0]):
            id_counts[row[0]] = id_counts.get(row[0], 0) + 1

    kept = []
    rejected = []
    for lineno, row in enumerate(rows, start=1):
        quote_line = row[0] if row else ""
        if not row or len(row) != len(QUOTES_HEADER):
            rejected.append(lineno)
            continue
        if not is_id(quote_line) or id_counts.get(quote_line, 0) > 1:
            rejected.append(lineno)
            continue
        sku, qty_s, list_s, disc_s = row[1], row[2], row[3], row[4]
        if (not is_id(sku) or not is_canonical_int(qty_s)
                or not is_canonical_int(list_s) or not is_canonical_int(disc_s)):
            rejected.append(lineno)
            continue
        qty = int(qty_s)
        discount_bp = int(disc_s)
        if qty <= 0 or discount_bp > 10000:
            rejected.append(lineno)
            continue
        kept.append({
            "quote_line": quote_line,
            "sku": sku,
            "qty": qty,
            "list_unit_cents": int(list_s),
            "discount_bp": discount_bp,
        })
    return kept, rejected


def compute_actions(kept, catalog):
    actions = []
    for item in kept:
        sku = item["sku"]
        qty = item["qty"]
        net = (item["list_unit_cents"] * (10000 - item["discount_bp"]) + 5000) // 10000
        revenue = qty * net
        if sku not in catalog:
            actions.append({
                "quote_line": sku and item["quote_line"],
                "sku": sku,
                "qty": qty,
                "net_unit_cents": net,
                "min_unit_cents": "",
                "margin_bp": "",
                "line_revenue_cents": revenue,
                "line_profit_cents": "",
                "status": "unknown_sku",
            })
            continue
        unit_cost, min_margin_bp, active = catalog[sku]
        denom = 10000 - min_margin_bp
        min_unit = (unit_cost * 10000 + denom - 1) // denom
        margin = ((net - unit_cost) * 10000) // net if net > 0 else ""
        profit = qty * (net - unit_cost)
        if not active:
            status = "inactive_sku"
        elif net == 0:
            status = "zero_net"
        elif net < min_unit:
            status = "below_margin"
        else:
            status = "approved"
        actions.append({
            "quote_line": item["quote_line"],
            "sku": sku,
            "qty": qty,
            "net_unit_cents": net,
            "min_unit_cents": min_unit,
            "margin_bp": margin,
            "line_revenue_cents": revenue,
            "line_profit_cents": profit,
            "status": status,
        })
    actions.sort(key=lambda a: a["quote_line"])
    return actions


def write_outputs(output_dir, actions, audit):
    os.makedirs(output_dir, exist_ok=True)
    csv_path = os.path.join(output_dir, "quote_actions.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["quote_line", "sku", "qty", "net_unit_cents",
                         "min_unit_cents", "margin_bp",
                         "line_revenue_cents", "line_profit_cents", "status"])
        for a in actions:
            writer.writerow([a["quote_line"], a["sku"], a["qty"],
                             a["net_unit_cents"], a["min_unit_cents"],
                             a["margin_bp"], a["line_revenue_cents"],
                             a["line_profit_cents"], a["status"]])
    json_path = os.path.join(output_dir, "audit.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(audit, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def main():
    parser = argparse.ArgumentParser(description="Synthetic offer check")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    input_dir = args.input
    output_dir = args.output

    if not os.path.isdir(input_dir):
        die("input directory does not exist")
    catalog_path = os.path.join(input_dir, "catalog.csv")
    quotes_path = os.path.join(input_dir, "quotes.csv")
    if not os.path.isfile(catalog_path):
        die("missing catalog.csv")
    if not os.path.isfile(quotes_path):
        die("missing quotes.csv")

    if os.path.exists(output_dir):
        if not os.path.isdir(output_dir):
            die("output path is not a directory")
        if os.listdir(output_dir):
            die("output directory is not empty")

    catalog_ok, catalog_rows, catalog_raw = read_csv_file(catalog_path, CATALOG_HEADER)
    if not catalog_ok:
        die("catalog.csv has a broken header")
    quotes_ok, quotes_rows, quotes_raw = read_csv_file(quotes_path, QUOTES_HEADER)
    if not quotes_ok:
        die("quotes.csv has a broken header")

    catalog_lookup, rejected_catalog = catalog_validate(catalog_rows)
    kept_quotes, rejected_quotes = quotes_validate(quotes_rows)
    actions = compute_actions(kept_quotes, catalog_lookup)

    approved_revenue = sum(a["line_revenue_cents"] for a in actions if a["status"] == "approved")
    approved_profit = sum(a["line_profit_cents"] for a in actions if a["status"] == "approved")

    audit = {
        "rejected_catalog_rows": rejected_catalog,
        "rejected_quote_rows": rejected_quotes,
        "source_sha256": {
            "catalog.csv": hashlib.sha256(catalog_raw).hexdigest(),
            "quotes.csv": hashlib.sha256(quotes_raw).hexdigest(),
        },
        "approved_revenue_cents": approved_revenue,
        "approved_profit_cents": approved_profit,
        "disclaimer": DISCLAIMER,
    }

    write_outputs(output_dir, actions, audit)
    sys.exit(0)


if __name__ == "__main__":
    main()
