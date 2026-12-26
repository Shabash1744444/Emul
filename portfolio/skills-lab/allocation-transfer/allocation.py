#!/usr/bin/env python3
"""Synthetic warehouse allocation experiment (offline, stdlib only).

Reads stock.csv and orders.csv from --input, writes recommendations to
--output. No network, no shell, no real order/payment/stock operations.
"""
import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]*')
ZERO_INT_RE = re.compile(r'0|[1-9][0-9]*')
POS_INT_RE = re.compile(r'[1-9][0-9]*')
DATE_RE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
MAX_QTY = 1000000

STOCK_HEADER = ['warehouse', 'sku', 'on_hand', 'reserved']
ORDER_HEADER = ['line_id', 'order_id', 'priority', 'requested_date',
                'warehouse', 'sku', 'qty', 'allow_transfer']
DISCLAIMER = ('Synthetic experiment output: recommendations only; no actual '
              'order, payment, or stock operations were performed.')


def die(message):
    sys.stderr.write('error: {}\n'.format(message))
    raise SystemExit(1)


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def read_data_rows(path, header):
    try:
        with path.open('r', encoding='utf-8-sig', newline='') as handle:
            rows = list(csv.reader(handle))
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        die('cannot read {}: {}'.format(path.name, exc))
    if not rows or rows[0] != header:
        die('{}: header must be exactly {}'.format(path.name, ','.join(header)))
    return rows[1:]


def canon_int(text, allow_zero):
    if allow_zero:
        if not ZERO_INT_RE.fullmatch(text):
            return None
    elif not POS_INT_RE.fullmatch(text):
        return None
    value = int(text)
    if value > MAX_QTY:
        return None
    return value


def parse_stock(rows):
    dup = Counter()
    for row in rows:
        if len(row) == 4:
            dup[(row[0].strip(), row[1].strip())] += 1
    rejected = []
    records = []
    for index, row in enumerate(rows, 1):
        if len(row) != 4:
            rejected.append(index)
            continue
        warehouse, sku, on_hand, reserved = row
        if dup[(warehouse.strip(), sku.strip())] > 1:
            rejected.append(index)
            continue
        if not ID_RE.fullmatch(warehouse) or not ID_RE.fullmatch(sku):
            rejected.append(index)
            continue
        on_hand_value = canon_int(on_hand, True)
        reserved_value = canon_int(reserved, True)
        if on_hand_value is None or reserved_value is None or reserved_value > on_hand_value:
            rejected.append(index)
            continue
        records.append((warehouse, sku, on_hand_value, reserved_value))
    return records, rejected


def parse_orders(rows):
    dup = Counter()
    for row in rows:
        if len(row) == 8:
            dup[row[0].strip()] += 1
    rejected = []
    records = []
    for index, row in enumerate(rows, 1):
        if len(row) != 8:
            rejected.append(index)
            continue
        line_id, order_id, priority, requested_date, warehouse, sku, qty, allow_transfer = row
        if dup[line_id.strip()] > 1:
            rejected.append(index)
            continue
        if not (ID_RE.fullmatch(line_id) and ID_RE.fullmatch(order_id)
                and ID_RE.fullmatch(warehouse) and ID_RE.fullmatch(sku)):
            rejected.append(index)
            continue
        if priority not in ('urgent', 'standard'):
            rejected.append(index)
            continue
        if allow_transfer not in ('yes', 'no'):
            rejected.append(index)
            continue
        if not DATE_RE.fullmatch(requested_date):
            rejected.append(index)
            continue
        try:
            date(int(requested_date[0:4]), int(requested_date[5:7]), int(requested_date[8:10]))
        except ValueError:
            rejected.append(index)
            continue
        qty_value = canon_int(qty, False)
        if qty_value is None:
            rejected.append(index)
            continue
        records.append({'line_id': line_id, 'order_id': order_id, 'priority': priority,
                        'requested_date': requested_date, 'warehouse': warehouse,
                        'sku': sku, 'qty': qty_value, 'allow_transfer': allow_transfer})
    return records, rejected


def write_csv(path, header, rows):
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle, lineterminator='\n')
        writer.writerow(header)
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(
        description='Synthetic warehouse allocation experiment (offline, recommendations only).')
    parser.add_argument('--input', required=True, help='input directory containing stock.csv and orders.csv')
    parser.add_argument('--output', required=True, help='output directory (must be absent or empty)')
    args = parser.parse_args()

    input_dir = Path(args.input)
    output_dir = Path(args.output)

    if output_dir.is_symlink():
        die('output path is a symlink: {}'.format(output_dir))
    if output_dir.exists():
        if not output_dir.is_dir():
            die('output path exists and is not a directory: {}'.format(output_dir))
        if any(output_dir.iterdir()):
            die('output directory is not empty; refusing to alter existing files: {}'.format(output_dir))
    try:
        if output_dir.resolve() == input_dir.resolve():
            die('output and input paths are identical: {}'.format(output_dir))
    except OSError as exc:
        die('cannot resolve paths: {}'.format(exc))

    if not input_dir.is_dir():
        die('input directory not found: {}'.format(input_dir))
    stock_path = input_dir / 'stock.csv'
    orders_path = input_dir / 'orders.csv'
    for path in (stock_path, orders_path):
        if not path.is_file():
            die('missing input file: {}'.format(path.name))

    source_sha256 = {'stock.csv': sha256_file(stock_path), 'orders.csv': sha256_file(orders_path)}
    stock_rows = read_data_rows(stock_path, STOCK_HEADER)
    order_rows = read_data_rows(orders_path, ORDER_HEADER)

    stock_records, rejected_stock = parse_stock(stock_rows)
    order_records, rejected_orders = parse_orders(order_rows)

    available = {}
    initial_available = {}
    allocated_by_key = Counter()
    for warehouse, sku, on_hand, reserved in stock_records:
        key = (warehouse, sku)
        available[key] = on_hand - reserved
        initial_available[key] = on_hand - reserved

    warehouses_by_sku = defaultdict(list)
    for warehouse, sku, _, _ in stock_records:
        warehouses_by_sku[sku].append(warehouse)
    for sku in warehouses_by_sku:
        warehouses_by_sku[sku].sort()

    order_records.sort(key=lambda o: (0 if o['priority'] == 'urgent' else 1,
                                      o['requested_date'], o['line_id']))

    line_actions = []
    allocations = []
    for order in order_records:
        sku = order['sku']
        home = order['warehouse']
        remaining = order['qty']
        key = (home, sku)
        if key in available and available[key] > 0:
            take = min(remaining, available[key])
            available[key] -= take
            allocated_by_key[key] += take
            remaining -= take
            allocations.append((order['line_id'], home, sku, take))
        if order['allow_transfer'] == 'yes' and remaining > 0:
            for warehouse in warehouses_by_sku.get(sku, ()):
                if warehouse == home:
                    continue
                key = (warehouse, sku)
                if available[key] > 0:
                    take = min(remaining, available[key])
                    available[key] -= take
                    allocated_by_key[key] += take
                    remaining -= take
                    allocations.append((order['line_id'], warehouse, sku, take))
                    if remaining == 0:
                        break
        allocated = order['qty'] - remaining
        if allocated == order['qty']:
            status = 'full'
        elif allocated > 0:
            status = 'partial'
        else:
            status = 'backorder'
        line_actions.append((order['line_id'], order['order_id'], sku,
                             order['qty'], allocated, remaining, status))

    summary = [(warehouse, sku, initial_available[(warehouse, sku)],
                allocated_by_key[(warehouse, sku)], available[(warehouse, sku)])
               for warehouse, sku in sorted(available)]

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / 'line_actions.csv',
              ['line_id', 'order_id', 'sku', 'requested_qty', 'allocated_qty', 'backorder_qty', 'status'],
              line_actions)
    write_csv(output_dir / 'allocations.csv',
              ['line_id', 'warehouse', 'sku', 'allocated_qty'], allocations)
    write_csv(output_dir / 'stock_summary.csv',
              ['warehouse', 'sku', 'initial_available', 'allocated_qty', 'remaining_available'], summary)

    audit = {
        'rejected_stock_rows': rejected_stock,
        'rejected_order_rows': rejected_orders,
        'source_sha256': source_sha256,
        'disclaimer': DISCLAIMER,
    }
    with (output_dir / 'audit.json').open('w', encoding='utf-8') as handle:
        json.dump(audit, handle, indent=2)
        handle.write('\n')

    sys.stdout.write('wrote line_actions.csv, allocations.csv, stock_summary.csv, audit.json to {}\n'.format(output_dir))
    return 0


if __name__ == '__main__':
    sys.exit(main())
