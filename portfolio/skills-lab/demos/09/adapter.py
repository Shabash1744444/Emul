#!/usr/bin/env python3
"""CLI adapter stitching VLM accepted CSV + review JSON into delivery.csv and audit.json."""

import argparse
import csv
import json
import os
import sys


def safe_csv_field(value):
    """Guard against spreadsheet formula injection."""
    if value is None:
        return ""
    s = str(value)
    if s and s[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + s
    return s


def parse_int(val):
    """Return int or None."""
    try:
        n = int(str(val).strip())
        return n
    except (ValueError, TypeError):
        return None


def validate_fields(fields):
    """fields dict must have sku, lot, qty (positive), printed_check (two-digit 0-99)."""
    if not isinstance(fields, dict):
        return False
    sku = fields.get("sku")
    lot = fields.get("lot")
    qty = fields.get("qty")
    pc = fields.get("printed_check")
    if not sku or not str(sku).strip():
        return False
    if not lot or not str(lot).strip():
        return False
    q = parse_int(qty)
    p = parse_int(pc)
    if q is None or q <= 0:
        return False
    if p is None or p < 0 or p > 99:
        return False
    return True


def load_accepted_csv(path):
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append({
                "source_file": (row.get("source_file") or "").strip(),
                "sku": (row.get("sku") or "").strip(),
                "lot": (row.get("lot") or "").strip(),
                "qty_raw": row.get("qty"),
                "printed_check_raw": row.get("printed_check"),
            })
    return rows


def load_review_json(path):
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("Review JSON must be an array")
    results = []
    for item in data:
        results.append({
            "source_file": (item.get("file") or "").strip(),
            "status": (item.get("status") or "").strip().lower(),
            "fields": item.get("fields") or {},
            "reasons": item.get("reasons") or [],
            "source_sha256": (item.get("source_sha256") or "").strip(),
        })
    return results


def load_expected_csv(path):
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append({
                "line_id": (row.get("line_id") or "").strip(),
                "sku": (row.get("sku") or "").strip(),
                "lot": (row.get("lot") or "").strip(),
                "item_name": (row.get("item_name") or "").strip(),
                "expected_qty_raw": row.get("expected_qty"),
                "damaged_qty_raw": row.get("damaged_qty"),
            })
    return rows

def build_adapter(accepted_rows, review_items, expected_rows):
    """Returns (delivery_rows, audit_dict)."""

    # --- Index sources by source_file ---
    accepted_by_file = {}
    for r in accepted_rows:
        sf = r["source_file"]
        if sf not in accepted_by_file:
            accepted_by_file[sf] = []
        accepted_by_file[sf].append(r)

    review_by_file = {}
    for r in review_items:
        sf = r["source_file"]
        if sf not in review_by_file:
            review_by_file[sf] = []
        review_by_file[sf].append(r)

    all_source_files = sorted(set(accepted_by_file.keys()) | set(review_by_file.keys()))

    # --- Build source records ---
    sources = {}  # source_file -> record dict

    for sf in all_source_files:
        acc_list = accepted_by_file.get(sf, [])
        rev_list = review_by_file.get(sf, [])

        rec = {
            "source_file": sf,
            "status": "review",
            "reason": "",
            "sku": None,
            "lot": None,
            "qty": None,
            "printed_check": None,
            "source_sha256": "",
            "known_pairs": set(),   # all (sku, lot) pairs extractable from any record
        }

        # ---- Collect every valid (sku, lot) pair from ALL records ----
        # CSV side
        for acc in acc_list:
            sku_c = str(acc["sku"]).strip() if acc.get("sku") is not None else None
            lot_c = str(acc["lot"]).strip() if acc.get("lot") is not None else None
            if sku_c and lot_c:
                rec["known_pairs"].add((sku_c, lot_c))

        # JSON side
        for rev in rev_list:
            fields = rev.get("fields") or {}
            sku_j = str(fields.get("sku", "")).strip() if fields.get("sku") is not None else None
            lot_j = str(fields.get("lot", "")).strip() if fields.get("lot") is not None else None
            if sku_j and lot_j:
                rec["known_pairs"].add((sku_j, lot_j))

        # ---- Now apply gating logic (may continue early) ----

        dup_in_accepted = len(acc_list) > 1
        dup_in_review = len(rev_list) > 1
        in_both = len(acc_list) >= 1 and len(rev_list) >= 1

        if dup_in_accepted:
            rec["status"] = "review"
            rec["reason"] = f"duplicate source_file in accepted CSV ({len(acc_list)} entries)"
            sources[sf] = rec
            continue

        if dup_in_review:
            rec["status"] = "review"
            rec["reason"] = f"duplicate source_file in review JSON ({len(rev_list)} entries)"
            sources[sf] = rec
            continue

        if not in_both:
            which = "accepted CSV only" if acc_list and not rev_list else "review JSON only"
            rec["status"] = "review"
            rec["reason"] = f"source present in {which}; must appear exactly once in both files"
            sources[sf] = rec
            continue

        # Exactly once in both files
        acc = acc_list[0]
        rev = rev_list[0]

        if rev["status"] != "accepted":
            rec["status"] = "review"
            rec["reason"] = f"JSON status is '{rev['status']}', not accepted"
            sources[sf] = rec
            continue

        fields = rev.get("fields") or {}
        if not validate_fields(fields):
            rec["status"] = "review"
            rec["reason"] = "fields invalid in review JSON"
            sources[sf] = rec
            continue

        sku_j = str(fields["sku"]).strip()
        lot_j = str(fields["lot"]).strip()
        qty_j = parse_int(fields["qty"])
        pc_j = parse_int(fields["printed_check"])

        sku_c = acc["sku"]
        lot_c = acc["lot"]
        qty_c = parse_int(acc["qty_raw"])
        pc_c = parse_int(acc["printed_check_raw"])

        if qty_c is None or qty_c <= 0:
            rec["status"] = "review"
            rec["reason"] = "CSV qty invalid (must be positive integer)"
            sources[sf] = rec
            continue

        if pc_c is None or pc_c < 0 or pc_c > 99:
            rec["status"] = "review"
            rec["reason"] = "CSV printed_check invalid (must be two-digit 0-99)"
            sources[sf] = rec
            continue

        # Record known pair for blocking logic
        rec["sku"] = sku_c
        rec["lot"] = lot_c
        rec["qty"] = qty_c
        rec["printed_check"] = pc_c
        rec["source_sha256"] = rev.get("source_sha256", "")

        # Exact agreement check between CSV and JSON
        mismatches = []
        if sku_j != sku_c:
            mismatches.append(f"SKU mismatch: CSV={sku_c} JSON={sku_j}")
        if lot_j != lot_c:
            mismatches.append(f"LOT mismatch: CSV={lot_c} JSON={lot_j}")
        if qty_j != qty_c:
            mismatches.append(f"qty mismatch: CSV={qty_c} JSON={qty_j}")
        if pc_j != pc_c:
            mismatches.append(f"printed_check mismatch: CSV={pc_c} JSON={pc_j}")

        if mismatches:
            rec["status"] = "review"
            rec["reason"] = "; ".join(mismatches)
            sources[sf] = rec
            continue

        # All checks pass — mark as accepted (will be used/unmatched later)
        rec["status"] = "accepted"
        sources[sf] = rec

    # --- Index expected orders ---
    line_id_counts = {}
    pair_counts = {}
    for row in expected_rows:
        lid = row["line_id"]
        pair = (row["sku"], row["lot"])
        line_id_counts[lid] = line_id_counts.get(lid, 0) + 1
        pair_counts[pair] = pair_counts.get(pair, 0) + 1

    invalid_line_ids = {lid for lid, cnt in line_id_counts.items() if cnt > 1}
    invalid_pairs = {pair for pair, cnt in pair_counts.items() if cnt > 1}

    # --- Determine order status ---
    order_status = {}  # index -> dict

    for idx, row in enumerate(expected_rows):
        lid = row["line_id"]
        sku = row["sku"]
        lot = row["lot"]
        pair = (sku, lot)

        if lid in invalid_line_ids:
            order_status[idx] = {
                "status": "review",
                "reason": f"duplicate line_id '{lid}'",
                "sources": [],
            }
            continue

        if pair in invalid_pairs:
            order_status[idx] = {
                "status": "review",
                "reason": f"duplicate (SKU,LOT) pair ({sku},{lot})",
                "sources": [],
            }
            continue

        # Find sources matching this exact pair
        matched_accepted = []
        blocked_by_review = False
        block_reasons = []

        for sf in all_source_files:
            rec = sources[sf]
            # Check known_pairs (covers duplicates, tampered, missing CSV, etc.)
            if pair in rec["known_pairs"]:
                if rec["status"] == "accepted":
                    matched_accepted.append(sf)
                else:
                    # Any non-accepted source with a known matching pair blocks
                    blocked_by_review = True
                    block_reasons.append(
                        f"source '{sf}' on review for this pair: {rec['reason']}"
                    )

        if blocked_by_review:
            order_status[idx] = {
                "status": "review",
                "reason": "; ".join(block_reasons),
                "sources": sorted(matched_accepted),
            }
            continue

        if not matched_accepted:
            # No labels found for this order → review (missing labels)
            order_status[idx] = {
                "status": "review",
                "reason": "no accepted source labels for this (SKU,LOT)",
                "sources": [],
            }
            continue

        # Compute delivered qty from matched accepted sources
        total_qty = sum(sources[sf]["qty"] for sf in matched_accepted)

        expected_qty = parse_int(row["expected_qty_raw"])
        damaged_qty = parse_int(row["damaged_qty_raw"])

        if expected_qty is None or expected_qty < 0:
            order_status[idx] = {
                "status": "review",
                "reason": f"expected_qty invalid: {row['expected_qty_raw']}",
                "sources": sorted(matched_accepted),
            }
            continue

        if damaged_qty is None or damaged_qty < 0 or damaged_qty > total_qty:
            order_status[idx] = {
                "status": "review",
                "reason": f"damaged_qty {row['damaged_qty_raw']} invalid (must be 0..{total_qty})",
                "sources": sorted(matched_accepted),
            }
            continue

        # All checks pass → ready
        note_parts = [f"lot={lot}"]
        for sf in sorted(matched_accepted):
            note_parts.append(f"source={sf}")

        order_status[idx] = {
            "status": "ready",
            "reason": "",
            "sources": sorted(matched_accepted),
            "delivered_qty": total_qty,
            "damaged_qty": damaged_qty,
            "expected_qty": expected_qty,
            "note": "; ".join(note_parts),
        }

    # --- Determine which sources are actually used (exported in ready orders) ---
    used_source_ids = set()
    for idx, st in order_status.items():
        if st["status"] == "ready":
            for sf in st["sources"]:
                used_source_ids.add(sf)

    # Downgrade accepted sources not exported to unmatched; mark used sources as used with reason
    for sf in all_source_files:
        rec = sources[sf]
        if rec["status"] == "accepted":
            if sf in used_source_ids:
                rec["status"] = "used"
                rec["reason"] = "valid accepted source exported to matched order"
            else:
                rec["status"] = "unmatched"
                rec["reason"] = "valid accepted source but no matching ready order exported"

    # --- Build delivery rows (only ready orders) ---
    delivery_rows = []
    for idx, row in enumerate(expected_rows):
        st = order_status.get(idx, {})
        if st["status"] == "ready":
            delivery_rows.append({
                "line_id": row["line_id"],
                "sku": row["sku"],
                "item_name": row["item_name"],
                "expected_qty": st["expected_qty"],
                "delivered_qty": st["delivered_qty"],
                "damaged_qty": st["damaged_qty"],
                "note": st["note"],
            })

    # --- Build audit dict ---
    audit_orders = []
    for idx, row in enumerate(expected_rows):
        st = order_status.get(idx, {})
        entry = {
            "line_id": row["line_id"],
            "status": st.get("status", "review"),
            "reason": st.get("reason", ""),
        }
        if st.get("status") == "ready":
            entry["sources"] = sorted(st.get("sources", []))
            entry["delivered_qty"] = st["delivered_qty"]
            entry["damaged_qty"] = st["damaged_qty"]
        audit_orders.append(entry)

    audit_sources = []
    for sf in all_source_files:
        rec = sources[sf]
        entry = {
            "source_file": sf,
            "status": rec["status"],
            "reason": rec["reason"],
        }
        if rec["sku"] is not None:
            entry["sku"] = rec["sku"]
            entry["lot"] = rec["lot"]
        if rec.get("source_sha256"):
            entry["source_sha256"] = rec["source_sha256"]
        audit_sources.append(entry)

    audit = {"orders": audit_orders, "sources": audit_sources}

    return delivery_rows, audit


DELIVERY_HEADERS = ["line_id", "sku", "item_name", "expected_qty", "delivered_qty", "damaged_qty", "note"]


def write_delivery_csv(rows, out_dir):
    path = os.path.join(out_dir, "delivery.csv")
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=DELIVERY_HEADERS, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for row in rows:
            safe_row = {k: safe_csv_field(v) for k, v in row.items()}
            # Keep numeric fields as ints (no injection guard needed for integers)
            safe_row["expected_qty"] = row["expected_qty"]
            safe_row["delivered_qty"] = row["delivered_qty"]
            safe_row["damaged_qty"] = row["damaged_qty"]
            writer.writerow(safe_row)


def write_audit_json(audit, out_dir):
    path = os.path.join(out_dir, "audit.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(audit, f, indent=2, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(
        description="Stitch VLM accepted CSV + review JSON + expected order CSV into delivery.csv and audit.json"
    )
    parser.add_argument("--accepted", required=True, help="Path to accepted CSV from VLM")
    parser.add_argument("--review", required=True, help="Path to review JSON array from VLM")
    parser.add_argument("--expected", required=True, help="Path to expected order CSV")
    parser.add_argument("--out", required=True, help="Output directory (must exist)")

    args = parser.parse_args()

    if not os.path.isdir(args.out):
        print(f"ERROR: output directory '{args.out}' does not exist", file=sys.stderr)
        sys.exit(1)

    accepted_rows = load_accepted_csv(args.accepted)
    review_items = load_review_json(args.review)
    expected_rows = load_expected_csv(args.expected)

    delivery_rows, audit = build_adapter(accepted_rows, review_items, expected_rows)

    write_delivery_csv(delivery_rows, args.out)
    write_audit_json(audit, args.out)

    print(f"Wrote {len(delivery_rows)} delivery rows and audit with "
          f"{len(audit['orders'])} orders, {len(audit['sources'])} sources to '{args.out}'")


if __name__ == "__main__":
    main()