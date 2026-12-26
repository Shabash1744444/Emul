#!/usr/bin/env python3
"""
chain.py — Local production CLI: order exception reconciliation, stock recommendation
comparison, and action generation. No network, no ERP, no shell, no procurement.

Usage:
    python3 chain.py --input <dir> --output <dir>

Reads (UTF-8 BOM): orders.csv, order_exceptions.csv, replenishment.csv
Writes (UTF-8 BOM): order_actions.csv, sku_actions.csv, audit.json
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys

# ---------------------------------------------------------------------------
# Constants / patterns
# ---------------------------------------------------------------------------
ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]*')
NONNEG_INT_RE = re.compile(r'0|[1-9][0-9]*')
MAX_VAL = 1_000_000

VALID_EXCEPTION_STATUSES = {'overdue', 'at_risk', 'overdelivered', 'completed_late'}

MASTER_FIELDS = ['order_id', 'sku', 'ordered_qty', 'promised_date', 'allocated_qty']
EXCEPTION_FIELDS = ['row', 'order_id', 'status', 'delivered_qty', 'remaining_qty',
                    'shortage_qty', 'days_overdue']
STOCK_FIELDS = ['row', 'sku', 'status', 'available', 'lead_need', 'target',
                'shortfall', 'suggested_qty', 'urgent']

ORDER_ACTIONS_FIELDS = ['order_id', 'sku', 'status', 'shortage_qty', 'action']
SKU_ACTIONS_FIELDS = ['sku', 'open_order_shortage', 'recommendation_qty', 'state']


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def is_valid_id(val):
    return val is not None and ID_RE.fullmatch(val)


def is_valid_nonneg_int(val):
    """Strict non-negative integer string, <= MAX_VAL."""
    if val is None:
        return False
    if not NONNEG_INT_RE.fullmatch(val):
        return False
    try:
        n = int(val)
    except ValueError:
        return False
    return 0 <= n <= MAX_VAL


def parse_int_strict(val):
    """Return int or None."""
    if is_valid_nonneg_int(val):
        return int(val)
    return None


# ---------------------------------------------------------------------------
# Load CSV with utf-8-sig, quote-safe DictReader
# ---------------------------------------------------------------------------
def load_csv(path, expected_fields):
    """Returns (rows_list, header_ok). Each row is a dict. Missing/unreadable file returns ([], False)."""
    if not os.path.isfile(path):
        return [], False
    rows = []
    try:
        with open(path, encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != expected_fields:
                return rows, False
            for row in reader:
                rows.append(row)
    except (OSError, UnicodeDecodeError):
        return [], False
    return rows, True


# ---------------------------------------------------------------------------
# Parse and validate master orders
# ---------------------------------------------------------------------------
def parse_master(rows):
    """
    Returns (valid_orders dict order_id->record, errors list).
    Duplicate trimmed IDs → quarantine ALL occurrences.
    Each error includes data_row (1-based) and reason.
    Missing/extra CSV fields are rejected safely without crash.
    """
    REQUIRED_FIELDS = {'order_id', 'sku', 'ordered_qty', 'allocated_qty'}

    # First pass: detect duplicate trimmed order_ids across ALL rows
    trimmed_map = {}  # trimmed_id -> list of original row indices
    for idx, row in enumerate(rows):
        raw_oid = (row.get('order_id') or '')
        tid = raw_oid.strip()
        if tid not in trimmed_map:
            trimmed_map[tid] = []
        trimmed_map[tid].append(idx)

    dup_trimmed_ids = set()
    for tid, indices in trimmed_map.items():
        if len(indices) > 1:
            dup_trimmed_ids.add(tid)

    valid_orders = {}
    errors = []

    for idx, row in enumerate(rows):
        data_row = idx + 1  # 1-based excluding header
        raw_oid = (row.get('order_id') or '')
        tid = raw_oid.strip()

        # Reject ALL duplicate trimmed occurrences first
        if tid in dup_trimmed_ids:
            errors.append({'data_row': data_row, 'reason': 'duplicate_trimmed_order_id'})
            continue

        # Missing/extra fields check
        row_keys = set(row.keys())
        if not REQUIRED_FIELDS.issubset(row_keys):
            errors.append({'data_row': data_row, 'reason': 'missing_fields'})
            continue
        extra = row_keys - REQUIRED_FIELDS - {'promised_date'}
        if extra:
            errors.append({'data_row': data_row, 'reason': 'extra_fields'})
            continue

        if not is_valid_id(raw_oid):
            errors.append({'data_row': data_row, 'reason': 'invalid_order_id'})
            continue

        raw_sku = (row.get('sku') or '')
        if not is_valid_id(raw_sku):
            errors.append({'data_row': data_row, 'reason': 'invalid_sku'})
            continue

        ordered_qty = parse_int_strict(row.get('ordered_qty'))
        if ordered_qty is None or ordered_qty <= 0:
            errors.append({'data_row': data_row, 'reason': 'invalid_ordered_qty'})
            continue

        allocated_qty = parse_int_strict(row.get('allocated_qty'))
        if allocated_qty is None:
            errors.append({'data_row': data_row, 'reason': 'invalid_allocated_qty'})
            continue

        valid_orders[raw_oid] = {
            'order_id': raw_oid,
            'sku': raw_sku,
            'ordered_qty': ordered_qty,
            'allocated_qty': allocated_qty,
            'promised_date': row.get('promised_date', ''),
            'data_row': data_row,
        }

    return valid_orders, errors


def parse_exceptions(rows, valid_orders):
    """
    Returns (valid_exceptions list preserving input order, rejected_rows list).
    Duplicate trimmed exception IDs are counted FIRST; ALL duplicate rows rejected.
    Exception row must be strict positive <=1000000 and equal stored master data_row.
    Mismatched ID/row rejected before calculations.
    Missing/extra CSV fields rejected safely without crash.
    Preserves exact checks for status, numbers, qty consistency.
    """
    REQUIRED_FIELDS = {'row','order_id', 'status', 'delivered_qty', 'remaining_qty',
                       'shortage_qty', 'days_overdue'}

    # First pass: detect duplicate trimmed order_ids across ALL exception rows
    trimmed_map = {}  # trimmed_id -> list of original row indices
    for idx, row in enumerate(rows):
        raw_oid = (row.get('order_id') or '')
        tid = raw_oid.strip()
        if tid not in trimmed_map:
            trimmed_map[tid] = []
        trimmed_map[tid].append(idx)

    dup_trimmed_ids = set()
    for tid, indices in trimmed_map.items():
        if len(indices) > 1:
            dup_trimmed_ids.add(tid)

    valid = []
    rejected = []

    for idx, row in enumerate(rows):
        data_row = idx + 1  # 1-based DATA ROW in exception file (excluding header)
        raw_oid = (row.get('order_id') or '')
        tid = raw_oid.strip()

        # Reject ALL duplicate trimmed occurrences first
        if tid in dup_trimmed_ids:
            rejected.append(data_row)
            continue

        # Missing/extra fields check
        row_keys = set(row.keys())
        if not REQUIRED_FIELDS.issubset(row_keys):
            rejected.append(data_row)
            continue
        extra = row_keys - REQUIRED_FIELDS
        if extra:
            rejected.append(data_row)
            continue

        if not is_valid_id(raw_oid):
            rejected.append(data_row)
            continue

        # Must exist in master
        if raw_oid not in valid_orders:
            rejected.append(data_row)
            continue

        # Exception row must be strict positive integer <= 1000000
        exception_row = parse_int_strict(row.get('row'))
        if exception_row is None or exception_row <= 0 or exception_row > 1000000:
            rejected.append(data_row)
            continue

        # Must equal stored master data_row — reject mismatch before calculations
        master = valid_orders[raw_oid]
        if exception_row != master['data_row']:
            rejected.append(data_row)
            continue

        status = row.get('status', '')
        if status not in VALID_EXCEPTION_STATUSES:
            rejected.append(data_row)
            continue

        delivered_qty = parse_int_strict(row.get('delivered_qty'))
        remaining_qty = parse_int_strict(row.get('remaining_qty'))
        shortage_qty = parse_int_strict(row.get('shortage_qty'))
        days_overdue = parse_int_strict(row.get('days_overdue'))

        if delivered_qty is None or remaining_qty is None or shortage_qty is None or days_overdue is None:
            rejected.append(data_row)
            continue

        ordered = master['ordered_qty']
        allocated = master['allocated_qty']

        # Consistency checks
        expected_remaining = max(0, ordered - delivered_qty)
        if remaining_qty != expected_remaining:
            rejected.append(data_row)
            continue

        expected_shortage = max(0, remaining_qty - allocated)
        if shortage_qty != expected_shortage:
            rejected.append(data_row)
            continue

        # Status-specific rules
        if status == 'overdue':
            if not (remaining_qty > 0 and days_overdue > 0):
                rejected.append(data_row)
                continue
        elif status == 'at_risk':
            if not (shortage_qty > 0 and days_overdue == 0):
                rejected.append(data_row)
                continue
        elif status == 'overdelivered':
            if not (delivered_qty > ordered and days_overdue == 0):
                rejected.append(data_row)
                continue
        elif status == 'completed_late':
            if not (delivered_qty == ordered and days_overdue == 0):
                rejected.append(data_row)
                continue

        valid.append({
            'order_id': raw_oid,
            'sku': master['sku'],
            'status': status,
            'shortage_qty': shortage_qty,
            'delivered_qty': delivered_qty,
            'remaining_qty': remaining_qty,
            'days_overdue': days_overdue,
        })

    return valid, rejected

# ---------------------------------------------------------------------------
# Parse and validate stock recommendations
# ---------------------------------------------------------------------------
def parse_stock(rows):
    """
    Returns (valid_stock dict sku->record, rejected_rows list).
    Duplicate trimmed SKU → quarantine all occurrences.
    Only positive suggested_qty accepted.
    """
    # First pass: detect duplicate trimmed SKUs
    trimmed_map = {}
    for idx, row in enumerate(rows):
        raw_sku = (row.get('sku') or '')
        tid = raw_sku.strip()
        if tid not in trimmed_map:
            trimmed_map[tid] = []
        trimmed_map[tid].append(idx)

    dup_trimmed_skus = set()
    for tid, indices in trimmed_map.items():
        if len(indices) > 1:
            dup_trimmed_skus.add(tid)

    valid = {}
    rejected = []

    for idx, row in enumerate(rows):
        data_row = idx + 1
        raw_sku = (row.get('sku') or '')
        tid = raw_sku.strip()

        if tid in dup_trimmed_skus:
            rejected.append(data_row)
            continue

        if not is_valid_id(raw_sku):
            rejected.append(data_row)
            continue

        status = row.get('status', '')
        if status != 'order':
            rejected.append(data_row)
            continue

        suggested_qty = parse_int_strict(row.get('suggested_qty'))
        if suggested_qty is None or suggested_qty <= 0:
            rejected.append(data_row)
            continue

        valid[raw_sku] = {
            'sku': raw_sku,
            'suggested_qty': suggested_qty,
        }

    return valid, rejected


# ---------------------------------------------------------------------------
# Build order_actions
# ---------------------------------------------------------------------------
def build_order_actions(valid_exceptions):
    """Valid exceptions in original input order."""
    actions = []
    for exc in valid_exceptions:
        if exc['status'] in ('overdelivered', 'completed_late'):
            action = 'review_delivery'
        elif exc['shortage_qty'] > 0:
            action = 'check_procurement'
        else:
            action = 'expedite_order'
        actions.append({
            'order_id': exc['order_id'],
            'sku': exc['sku'],
            'status': exc['status'],
            'shortage_qty': str(exc['shortage_qty']),
            'action': action,
        })
    return actions


# ---------------------------------------------------------------------------
# Build sku_actions
# ---------------------------------------------------------------------------
def build_sku_actions(valid_exceptions, valid_stock):
    """
    Union of all valid stock recommendation SKUs and SKUs with positive shortage.
    Sorted ASCII order.
    """
    # Sum shortage per SKU once across all valid exceptions
    shortage_by_sku = {}
    for exc in valid_exceptions:
        sku = exc['sku']
        if sku not in shortage_by_sku:
            shortage_by_sku[sku] = 0
        shortage_by_sku[sku] += exc['shortage_qty']

    # Union of SKUs
    sku_set = set(valid_stock.keys())
    for sku, total in shortage_by_sku.items():
        if total > 0:
            sku_set.add(sku)

    sorted_skus = sorted(sku_set)

    results = []
    for sku in sorted_skus:
        shortage = shortage_by_sku.get(sku, 0)
        rec = valid_stock.get(sku)
        rec_qty = rec['suggested_qty'] if rec else None

        if shortage == 0:
            state = 'stock_only'
        elif rec is None:
            state = 'no_recommendation_data'
        elif rec_qty >= shortage:
            state = 'quantity_only_covers'
        else:
            state = 'quantity_gap'

        results.append({
            'sku': sku,
            'open_order_shortage': str(shortage),
            'recommendation_qty': str(rec_qty) if rec_qty is not None else '',
            'state': state,
        })

    return results


# ---------------------------------------------------------------------------
# Write CSV outputs (UTF-8 BOM, csv module for CRLF safety)
# ---------------------------------------------------------------------------
def write_csv(path, fields, rows):
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description='Order exception reconciliation chain')
    parser.add_argument('--input', required=True, help='Input directory')
    parser.add_argument('--output', required=True, help='Output directory')
    args = parser.parse_args()

    input_dir = args.input
    output_dir = args.output

    # Ensure output dir exists, never overwrite source files
    os.makedirs(output_dir, exist_ok=True)

    # Source file paths
    orders_path = os.path.join(input_dir, 'orders.csv')
    exceptions_path = os.path.join(input_dir, 'order_exceptions.csv')
    replenishment_path = os.path.join(input_dir, 'replenishment.csv')

    # SHA-256 audit of source files
    source_sha256 = {}
    for fname in ['orders.csv', 'order_exceptions.csv', 'replenishment.csv']:
        fpath = os.path.join(input_dir, fname)
        if os.path.isfile(fpath):
            source_sha256[fname] = sha256_file(fpath)

    # Load master orders
    master_rows, header_ok = load_csv(orders_path, MASTER_FIELDS)
    master_errors = []
    valid_orders = {}
    if not header_ok:
        master_errors.append({'reason': 'invalid_header', 'file': 'orders.csv'})
    else:
        valid_orders, master_errors = parse_master(master_rows)

    # Load exceptions
    exc_rows, exc_header_ok = load_csv(exceptions_path, EXCEPTION_FIELDS)
    rejected_exception_rows = []
    valid_exceptions = []
    if not exc_header_ok:
        # All rows rejected conceptually; but we cannot enumerate data rows without header.
        # Record nothing specific — file unusable.
        pass
    else:
        valid_exceptions, rejected_exception_rows = parse_exceptions(exc_rows, valid_orders)

    # Load stock/replenishment
    stock_rows, stock_header_ok = load_csv(replenishment_path, STOCK_FIELDS)
    rejected_stock_rows = []
    valid_stock = {}
    if not stock_header_ok:
        pass
    else:
        valid_stock, rejected_stock_rows = parse_stock(stock_rows)

    # Build outputs
    order_actions = build_order_actions(valid_exceptions)
    sku_actions = build_sku_actions(valid_exceptions, valid_stock)

    # Write CSVs
    write_csv(os.path.join(output_dir, 'order_actions.csv'), ORDER_ACTIONS_FIELDS, order_actions)
    write_csv(os.path.join(output_dir, 'sku_actions.csv'), SKU_ACTIONS_FIELDS, sku_actions)

    # Audit JSON
    audit = {
        'source_sha256': source_sha256,
        'rejected_exception_rows': rejected_exception_rows,
        'rejected_stock_rows': rejected_stock_rows,
        'master_errors': master_errors,
        'disclaimer': (
            'This output contains quantity comparisons only. It does not constitute a procurement decision, '
            'does not guarantee delivery dates, and does not imply that absence of a stock recommendation means '
            'stock is sufficient. Recommended quantities may already include known demand; order deficits are never '
            'added to recommendations. No automatic purchase order is generated.'
        ),
    }

    audit_path = os.path.join(output_dir, 'audit.json')
    with open(audit_path, 'w', encoding='utf-8') as f:
        json.dump(audit, f, indent=2, ensure_ascii=False)

    print(f"Done. Outputs written to {output_dir}")


if __name__ == '__main__':
    main()