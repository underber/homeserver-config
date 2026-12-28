#!/usr/bin/env python3
"""Import bank CSVs dropped into Downloads (queued by media-sort) into kakeibo-calendar.

Account name is decided from the filename. Unknown names are NOT guessed:
the file goes to failed/ and a notification is sent, so the user can rename
it (e.g. ドコモ銀行_2026-12.csv) and drop it again.
Logs counts only, never transaction contents.
"""
import collections
import csv
import io
import json
import re
import shutil
import sys
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

QUEUE = Path("/srv/incoming/bank-csv")
ARCHIVE = Path("/srv/data/bank-csv")
API = "http://127.0.0.1:8088"

ACCOUNT_PATTERNS = [
    (r"nyushukinmeisai|docomo|ドコモ", "ドコモ銀行"),
    (r"yucho|ゆうちょ|jp-?bank", "ゆうちょ銀行"),
    (r"mufg|三菱", "三菱UFJ銀行"),
    (r"smbc|三井住友", "三井住友銀行"),
    (r"mizuho|みずほ", "みずほ銀行"),
    (r"rakuten|楽天", "楽天銀行"),
    (r"sbi|住信", "住信SBIネット銀行"),
    (r"paypay|ペイペイ", "PayPay銀行"),
    (r"aeon|イオン", "イオン銀行"),
    (r"resona|りそな", "りそな銀行"),
    (r"sony|ソニー", "ソニー銀行"),
    (r"auじぶん|jibun", "auじぶん銀行"),
    (r"gmo|あおぞら", "GMOあおぞらネット銀行"),
    (r"shinsei|新生", "新生銀行"),
    (r"seven|セブン", "セブン銀行"),
    (r"lawson|ローソン", "ローソン銀行"),
    (r"minna|みんなの", "みんなの銀行"),
    (r"ui銀行|ui-bank", "UI銀行"),
]

def log(msg):
    print(f"bank-csv: {msg}", flush=True)

def notify(message):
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
            headers={"Title": "Bank CSV import"},
        )
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as exc:
        log(f"warning: ntfy failed: {type(exc).__name__}")

def account_for(filename):
    low = filename.lower()
    for pattern, account in ACCOUNT_PATTERNS:
        if re.search(pattern, low):
            return account
    return None

def post_multipart(path, fields, filename, data):
    boundary = uuid.uuid4().hex
    body = b""
    for name, value in fields.items():
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
    body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\nContent-Type: text/csv\r\n\r\n".encode()
    body += data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        API + path, data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())

def archive(src, subdir):
    dest_dir = ARCHIVE / subdir
    if subdir == "processed":
        dest_dir = dest_dir / datetime.now().strftime("%Y-%m")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists():
        dest = dest_dir / f"{src.stem}_{datetime.now().strftime('%Y%m%d%H%M%S')}{src.suffix}"
    shutil.move(str(src), str(dest))
    return dest


def read_rows(data):
    for enc in ("utf-8-sig", "cp932"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return None, None
    rows = list(csv.DictReader(io.StringIO(text)))
    return (rows[0].keys() if rows else []), rows

def is_card_csv(data):
    headers, rows = read_rows(data)
    return bool(headers) and "お取引日" in headers and "お取引金額" in headers

def merge_card_into_bank(bank_data, card_data):
    """Replace generic debit descriptions in bank rows with card merchant names."""
    _, card_rows = read_rows(card_data)
    headers, bank_rows = read_rows(bank_data)
    if not headers or "日付" not in headers or "出金金額(円)" not in headers:
        return None
    card = collections.defaultdict(list)
    for r in card_rows:
        try:
            amt = int(float(r["お取引金額"]))
        except (TypeError, ValueError):
            continue
        card[(r["お取引日"], amt)].append(r["お取引内容"])
    out = []
    for r in bank_rows:
        desc = r.get("内容", "")
        raw = (r.get("出金金額(円)") or "").replace(",", "")
        if raw:
            try:
                key = (r["日付"], int(raw))
            except ValueError:
                key = None
            if key and card.get(key):
                desc = card[key].pop(0)
        out.append({"日付": r["日付"], "内容": desc,
                    "出金金額(円)": r.get("出金金額(円)", ""),
                    "入金金額(円)": r.get("入金金額(円)", "")})
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["日付", "内容", "出金金額(円)", "入金金額(円)"])
    w.writeheader()
    w.writerows(out)
    return buf.getvalue().encode("utf-8-sig")

def process(src, card_src=None):
    account = account_for(src.name)
    if account is None:
        archive(src, "failed")
        log(f"{src.name}: unknown account, moved to failed")
        notify(f"銀行CSVの口座を判定できませんでした: {src.name}\nファイル名に銀行名を入れて再投入してください")
        return True
    data = src.read_bytes()
    if card_src is not None:
        merged = merge_card_into_bank(data, card_src.read_bytes())
        if merged is not None:
            data = merged
            log(f"{src.name}: merged card details from {card_src.name}")
    info = post_multipart("/api/csv/inspect", {}, src.name, data)
    mapping = info.get("mapping") or {}
    if mapping.get("date_col") is None or info.get("total_data_rows", 0) == 0:
        archive(src, "failed")
        log(f"{src.name}: inspect failed (rows={info.get('total_data_rows')}), moved to failed")
        notify(f"銀行CSVを読み取れませんでした: {src.name}")
        return True
    result = post_multipart("/api/csv/import", {"account_name": account, "deduplicate": "true"}, src.name, data)
    res = (result.get("results") or [{}])[0]
    inserted = res.get("inserted", res.get("inserted_count", "?"))
    skipped = res.get("skipped_count", res.get("skipped", "?"))
    archive(src, "processed")
    if card_src is not None:
        archive(card_src, "processed")
    log(f"{src.name}: account={account} inserted={inserted} skipped={skipped}")
    notify(f"{account}の明細を取り込みました: 新規{inserted}件 / 重複除外{skipped}件")
    return True

def main():
    QUEUE.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in QUEUE.iterdir() if p.is_file())
    if not files:
        log("queue empty")
        return 0
    failures = 0
    card_files = [p for p in files if is_card_csv(p.read_bytes())]
    bank_files = [p for p in files if p not in card_files]
    if card_files and not bank_files:
        log("card CSV waiting for bank CSV, leaving in queue")
        return 0
    for src in bank_files:
        card_src = card_files.pop(0) if card_files else None
        try:
            if not process(src, card_src):
                failures += 1
        except Exception as exc:
            failures += 1
            log(f"{src.name}: error {type(exc).__name__}: {exc}")
            try:
                archive(src, "failed")
            except Exception:
                pass
            notify(f"銀行CSVの取り込みに失敗しました: {src.name}")
    return 1 if failures else 0

if __name__ == "__main__":
    sys.exit(main())
