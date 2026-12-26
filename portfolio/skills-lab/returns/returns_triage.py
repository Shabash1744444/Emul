#!/usr/bin/env python3
# COMPLETE returns_triage.py -- offline hypothetical policy triage; no refunds/payments/network/ERP/DB/shell.
import argparse
import csv
import hashlib
import json
import os
import re

ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
NUM_RE = re.compile(r"[1-9][0-9]*")
MAXV = 1000000
SALES_COLS = ["order_id", "sku", "sold_qty", "unit_price_cents"]
RET_COLS = ["request_id", "order_id", "sku", "return_qty", "condition"]
CONDS = {"sealed", "opened", "damaged"}
DISCLAIMER = ("Hypothetical policy triage only. Local offline classification of fictional return "
              "requests against a fictional retailer policy; no refunds, credits, payments, or "
              "financial authorization are performed. credit_cents is informational and never issued.")


def fail(msg):
    raise SystemExit("error: " + msg)


def read_rows(path, cols):
    if not os.path.isfile(path):
        fail("missing input file " + path)
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    if not rows:
        fail(path + " is empty")
    if [h.strip() for h in rows[0]] != cols:
        fail(path + " header must be " + ",".join(cols))
    return rows[1:]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(65536), b""):
            h.update(b)
    return h.hexdigest()


def vid(v):
    return bool(ID_RE.fullmatch(v))


def vnum(v):
    return bool(NUM_RE.fullmatch(v)) and int(v) <= MAXV


def dupmap(rows, idx):
    d = {}
    for r in rows:
        k = r[idx].strip() if len(r) > idx else ""
        d[k] = d.get(k, 0) + 1
    return d


def write_csv(path, header, rows):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser(description="Offline returns triage (hypothetical policy only).")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()
    ind, outd = a.input, a.output
    if os.path.realpath(ind) == os.path.realpath(outd):
        fail("--output must not be the same directory as --input")
    if os.path.islink(outd):
        fail("--output must be a real directory, not a symlink")
    if os.path.exists(outd):
        if not os.path.isdir(outd):
            fail("--output must be a directory path")
        if os.listdir(outd):
            fail("--output directory must be empty; existing results are never overwritten or deleted")
    spath = os.path.join(ind, "sales.csv")
    rpath = os.path.join(ind, "returns.csv")
    sales = read_rows(spath, SALES_COLS)
    rets = read_rows(rpath, RET_COLS)

    sdup = dupmap(sales, 0)
    rdup = dupmap(rets, 0)

    master = {}
    rej_sales = []
    for i, r in enumerate(sales, 1):
        if (len(r) != 4 or sdup.get(r[0].strip(), 0) > 1
                or not vid(r[0]) or not vid(r[1])
                or not vnum(r[2]) or not vnum(r[3])):
            rej_sales.append(i)
        else:
            master[r[0]] = (r[1], int(r[2]), int(r[3]))

    actions = []
    rej_rets = []
    used = {}
    for i, r in enumerate(rets, 1):
        if (len(r) != 5 or rdup.get(r[0].strip(), 0) > 1
                or not vid(r[0]) or not vid(r[1]) or not vid(r[2])
                or not vnum(r[3]) or r[4] not in CONDS):
            rej_rets.append(i)
            continue
        oid, sku, q = r[1], r[2], int(r[3])
        if oid not in master:
            st, rs, cr = "review", "unknown_or_invalid_order", ""
        elif sku != master[oid][0]:
            st, rs, cr = "review", "sku_mismatch", ""
        elif r[4] != "sealed":
            st, rs, cr = "review", "condition_review", ""
        else:
            sold = master[oid][1]
            if used.get(oid, 0) + q > sold:
                st, rs, cr = "review", "quantity_exceeds_remaining", ""
            else:
                used[oid] = used.get(oid, 0) + q
                st, rs, cr = "approved", "within_policy", str(q * master[oid][2])
        actions.append([r[0], oid, sku, str(q), st, rs, cr])

    sums = {}
    for row in actions:
        if row[4] == "approved":
            s = sums.setdefault(row[2], [0, 0])
            s[0] += int(row[3])
            s[1] += int(row[6])
    summary = [[k, str(v[0]), str(v[1])] for k, v in sorted(sums.items())]

    if not os.path.isdir(outd):
        os.makedirs(outd, exist_ok=True)
    write_csv(os.path.join(outd, "return_actions.csv"),
              ["request_id", "order_id", "sku", "return_qty", "status", "reason", "credit_cents"],
              actions)
    write_csv(os.path.join(outd, "sku_summary.csv"),
              ["sku", "approved_return_qty", "credit_cents"], summary)
    audit = {
        "rejected_sales_rows": rej_sales,
        "rejected_return_rows": rej_rets,
        "source_sha256": {"sales.csv": sha256(spath), "returns.csv": sha256(rpath)},
        "disclaimer": DISCLAIMER,
    }
    apath = os.path.join(outd, "audit.json")
    tmp = apath + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(audit, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, apath)
    print("done: %d actions, %d rejected sales rows, %d rejected return rows"
          % (len(actions), len(rej_sales), len(rej_rets)))


if __name__ == "__main__":
    main()