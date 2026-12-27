#!/usr/bin/env python3
"""Import new kakeibo-calendar transactions into Firefly III via Data Importer.

- Targets previous + current month by default (or YYYY-MM args).
- Tracks imported kakeibo transaction IDs in a state file, so edits in
  kakeibo-calendar after import do not create duplicates in Firefly.
- Skips months whose account_name marks sample data, and months with
  multiple distinct account names (needs explicit account mapping).
- Logs counts only; never logs transaction details or tokens.
"""
import csv
import fcntl
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
from datetime import date
from pathlib import Path

KAKEIBO_DB = Path("/srv/docker/kakeibo-calendar/data/kakeibo.db")
STATE_FILE = Path("/srv/docker/firefly/kakeibo-import-state.json")
ACCOUNT_ID = 1  # Firefly asset account: 銀行口座
IMPORTER_DIR = "/var/www/html/storage/upload"
DRY_RUN = "--dry-run" in sys.argv


def log(msg):
    print(f"kakeibo-firefly-import: {msg}", flush=True)


def notify(message):
    if DRY_RUN:
        log(f"(dry-run) notify: {message}")
        return
    try:
        topic = ""
        for line in Path("/etc/homeserver-healthcheck.env").read_text().splitlines():
            if line.startswith("NTFY_TOPIC="):
                topic = line.split("=", 1)[1].strip().strip('"').strip("'")
        if not topic:
            return
        req = urllib.request.Request(
            f"http://127.0.0.1:8089/{topic}",
            data=message.encode(),
            headers={"Title": "kakeibo-firefly"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as exc:  # notification failure must not fail the import
        log(f"warning: ntfy failed: {type(exc).__name__}")


def load_state():
    if STATE_FILE.exists():
        return set(json.loads(STATE_FILE.read_text()).get("imported_ids", []))
    return set()


def save_state(ids):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"imported_ids": sorted(ids)}, indent=2))
    tmp.chmod(0o600)
    tmp.replace(STATE_FILE)


def journal_count():
    out = subprocess.run(
        ["docker", "exec", "firefly_db", "sh", "-c",
         'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -c '
         '"select count(*) from transaction_journals where deleted_at is null;"'],
        capture_output=True, text=True, timeout=60, check=True)
    return int(out.stdout.strip())


def target_months():
    args = [a for a in sys.argv[1:] if re.fullmatch(r"\d{4}-\d{2}", a)]
    if args:
        return args
    today = date.today()
    prev = date(today.year - (today.month == 1), today.month - 1 or 12, 1)
    return [prev.strftime("%Y-%m"), today.strftime("%Y-%m")]


def build_config(account_names):
    return {
        "date": "Y-m-d", "default_account": ACCOUNT_ID, "delimiter": "comma",
        "headers": True, "rules": False, "skip_form": True,
        "add_import_tag": True,
        "roles": ["date_transaction", "description", "amount", "_ignore",
                  "category-name", "account-name", "note"],
        "do_mapping": {str(i): i == 5 for i in range(7)},
        "mapping": {"5": {name: ACCOUNT_ID for name in account_names}},
        "duplicate_detection_method": "classic",
        "ignore_duplicate_lines": True,
        "ignore_duplicate_transactions": True,
        "unique_column_index": 0, "unique_column_type": "external-id",
        "specifics": [], "version": 3, "flow": "file", "conversion": True,
        "identifier": "", "connection": "", "ignore_spectre_categories": False,
        "map_all_data": False, "accounts": [], "date_range": "all",
        "date_range_number": 30, "date_range_unit": "d",
        "date_not_before": "", "date_not_after": "",
        "nordigen_country": "", "nordigen_bank": "",
        "nordigen_requisitions": [],
    }


def import_month(month, rows):
    """rows: list of dicts. Returns (ok, imported_delta, errors)."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["date", "description", "amount", "type", "category",
                     "source_account", "notes"])
    for t in rows:
        if t["outflow"] > 0:
            writer.writerow([t["tx_date"], t["description"], -t["outflow"],
                             "withdrawal", t["category"], t["account_name"],
                             t["memo"]])
        if t["inflow"] > 0:
            writer.writerow([t["tx_date"], t["description"], t["inflow"],
                             "deposit", t["category"], t["account_name"],
                             t["memo"]])
    config = build_config(sorted({t["account_name"] for t in rows}))
    before = journal_count()
    with tempfile.TemporaryDirectory() as td:
        csv_path = Path(td) / f"kakeibo-{month}.csv"
        json_path = Path(td) / f"kakeibo-{month}.json"
        csv_path.write_bytes(("\ufeff" + out.getvalue()).encode("utf-8"))
        json_path.write_text(json.dumps(config, ensure_ascii=False))
        for p in (csv_path, json_path):
            subprocess.run(["docker", "cp", str(p),
                            f"firefly_importer:{IMPORTER_DIR}/{p.name}"],
                           check=True, timeout=60)
        subprocess.run(["docker", "exec", "-u", "root", "firefly_importer",
                        "chown", "www-data:www-data",
                        f"{IMPORTER_DIR}/{csv_path.name}",
                        f"{IMPORTER_DIR}/{json_path.name}"],
                       check=True, timeout=60)
        try:
            proc = subprocess.run(
                ["docker", "exec", "firefly_importer", "php", "artisan",
                 "importer:import", f"{IMPORTER_DIR}/{json_path.name}",
                 f"{IMPORTER_DIR}/{csv_path.name}"],
                capture_output=True, text=True, timeout=600)
            combined = proc.stdout + proc.stderr
            m = re.search(r"Array contains (\d+) error", combined)
            errors = int(m.group(1)) if m else -1
            ok = proc.returncode == 0 and errors == 0
        finally:
            subprocess.run(["docker", "exec", "-u", "root", "firefly_importer",
                            "rm", "-f", f"{IMPORTER_DIR}/{csv_path.name}",
                            f"{IMPORTER_DIR}/{json_path.name}"],
                           timeout=60)
    return ok, journal_count() - before, errors


def main():
    lock = open("/tmp/kakeibo-firefly-import.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("another run in progress, skipping")
        return 0
    imported_ids = load_state()
    conn = sqlite3.connect(f"file:{KAKEIBO_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    failures = []
    for month in target_months():
        rows = [dict(r) for r in conn.execute(
            "select * from transactions where substr(tx_date,1,7)=? "
            "order by tx_date,id", (month,))]
        new_rows = [r for r in rows if r["id"] not in imported_ids]
        if not rows:
            log(f"{month}: no transactions")
            continue
        if any("サンプル" in r["account_name"] for r in rows):
            log(f"{month}: sample data, skipped ({len(rows)} rows)")
            continue
        if not new_rows:
            log(f"{month}: {len(rows)} rows, all already imported")
            continue
        accounts = sorted({r["account_name"] for r in new_rows})
        if len(accounts) > 1:
            log(f"{month}: multiple account names {accounts}, skipped")
            failures.append(f"{month}: 口座名が複数あるため自動取り込みを止めました")
            continue
        if DRY_RUN:
            log(f"{month}: dry-run, {len(new_rows)} new rows would be imported")
            continue
        ok, delta, errors = import_month(month, new_rows)
        log(f"{month}: new={len(new_rows)} imported_delta={delta} "
            f"errors={errors} ok={ok}")
        if ok:
            imported_ids.update(r["id"] for r in new_rows)
            save_state(imported_ids)
            if delta > 0:
                notify(f"家計簿 {month} の{delta}件をFireflyへ取り込みました")
        else:
            failures.append(f"{month}: Firefly取り込み失敗 (errors={errors})")
    for failure in failures:
        notify(failure)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
