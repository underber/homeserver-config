"""Flask web server and REST API for CSV-to-Calendar Excel kakeibo."""

from __future__ import annotations

import csv
import io
import json
import os
from datetime import date
from pathlib import Path

from flask import Flask, Response, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from app import csv_parser, excel_builder, gmail_import, storage

DATA_DIR = Path(os.environ.get("DATA_DIR", "/app/data"))
EXPORTS_DIR = DATA_DIR / "exports"

app = Flask(__name__, template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024  # 32 MB
session_key_path = DATA_DIR / "session.key"
if not session_key_path.exists():
    import secrets
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(session_key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as key_file:
            key_file.write(secrets.token_hex(32))
    except FileExistsError:
        pass
app.secret_key = session_key_path.read_text().strip()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=True,
)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

GMAIL_CLIENT_PATH = DATA_DIR / "gmail-client.json"
GMAIL_TOKEN_PATH = DATA_DIR / "gmail-token.json"
GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

storage.init_db()
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)


def _int_or_none(val) -> int | None:
    if val is None or val == "" or val == "none":
        return None
    return int(val)


def _gmail_flow(state=None):
    from google_auth_oauthlib.flow import Flow
    flow = Flow.from_client_secrets_file(str(GMAIL_CLIENT_PATH), scopes=GMAIL_SCOPES, state=state)
    flow.redirect_uri = url_for("api_gmail_callback", _external=True)
    return flow


def _gmail_credentials():
    if not GMAIL_TOKEN_PATH.exists():
        return None
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request as GoogleRequest
    creds = Credentials.from_authorized_user_file(str(GMAIL_TOKEN_PATH), GMAIL_SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(GoogleRequest())
        GMAIL_TOKEN_PATH.write_text(creds.to_json())
        os.chmod(GMAIL_TOKEN_PATH, 0o600)
    return creds if creds.valid else None


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/csv/inspect")
def api_inspect_csv():
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "CSVファイルが指定されていません。"}), 400
    raw = f.read()
    if not raw:
        return jsonify({"error": "空のファイルです。"}), 400
    info = csv_parser.inspect_csv(raw)
    return jsonify(info)


@app.post("/api/csv/import")
def api_import_csv():
    files = request.files.getlist("files") or ([request.files["file"]] if "file" in request.files else [])
    if not files:
        return jsonify({"error": "CSVファイルが指定されていません。"}), 400

    account_name = request.form.get("account_name", "").strip()
    deduplicate = request.form.get("deduplicate", "true").lower() != "false"
    rules = storage.list_rules()

    mapping = {
        "header_row": _int_or_none(request.form.get("header_row")),
        "date_col": _int_or_none(request.form.get("date_col")),
        "desc_col": _int_or_none(request.form.get("desc_col")),
        "outflow_col": _int_or_none(request.form.get("outflow_col")),
        "inflow_col": _int_or_none(request.form.get("inflow_col")),
        "amount_col": _int_or_none(request.form.get("amount_col")),
        "category_col": _int_or_none(request.form.get("category_col")),
        "type_col": _int_or_none(request.form.get("type_col")),
        "memo_col": _int_or_none(request.form.get("memo_col")),
        "sign_mode": request.form.get("sign_mode") or None,
    }
    has_custom_mapping = any(v is not None for v in mapping.values())

    results = []
    errors = []
    affected_months: set[str] = set()

    for f in files:
        raw = f.read()
        if not raw:
            continue
        fname = f.filename or "upload.csv"
        acct = account_name or Path(fname).stem
        try:
            parsed = csv_parser.parse_transactions(
                raw,
                account_name=acct,
                mapping=mapping if has_custom_mapping else None,
                rules=rules,
            )
            res = storage.insert_transactions(
                filename=fname,
                account_name=acct,
                transactions=parsed["transactions"],
                deduplicate=deduplicate,
            )
            for tx in parsed["transactions"]:
                affected_months.add(tx["tx_date"][:7])
            results.append(
                {
                    "filename": fname,
                    "encoding": parsed["encoding"],
                    "skipped_invalid_rows": parsed["skipped_rows"],
                    **res,
                }
            )
        except Exception as exc:
            errors.append({"filename": fname, "error": str(exc)})

    if not results and errors:
        return jsonify({"error": errors[0]["error"], "errors": errors}), 400

    return jsonify(
        {
            "results": results,
            "errors": errors,
            "affected_months": sorted(affected_months, reverse=True),
        }
    )


@app.get("/api/months")
def api_months():
    return jsonify({"months": storage.get_months_summary()})


@app.get("/api/gmail/status")
def api_gmail_status():
    return jsonify({
        "configured": GMAIL_CLIENT_PATH.exists(),
        "connected": bool(_gmail_credentials()),
        "pending_count": len(storage.list_mail_candidates()),
        "redirect_uri": url_for("api_gmail_callback", _external=True),
    })


@app.post("/api/gmail/client")
def api_gmail_client():
    uploaded = request.files.get("file")
    if not uploaded:
        return jsonify({"error": "Google OAuthのクライアントJSONを選択してください。"}), 400
    try:
        config = json.loads(uploaded.read())
        client = config.get("web")
        if not client or not client.get("client_id") or not client.get("client_secret"):
            raise ValueError
    except (ValueError, json.JSONDecodeError, AttributeError, UnicodeDecodeError):
        return jsonify({"error": "Google Cloudから取得したOAuthクライアントJSONではありません。"}), 400
    GMAIL_CLIENT_PATH.write_text(json.dumps(config))
    os.chmod(GMAIL_CLIENT_PATH, 0o600)
    GMAIL_TOKEN_PATH.unlink(missing_ok=True)
    return jsonify({"status": "ok"})


@app.get("/api/gmail/connect")
def api_gmail_connect():
    if not GMAIL_CLIENT_PATH.exists():
        return jsonify({"error": "先にGoogle OAuthクライアントJSONを設定してください。"}), 400
    flow = _gmail_flow()
    authorization_url, state = flow.authorization_url(
        access_type="offline", prompt="consent", include_granted_scopes="false"
    )
    session["gmail_oauth_state"] = state
    return redirect(authorization_url)


@app.get("/api/gmail/callback")
def api_gmail_callback():
    state = session.pop("gmail_oauth_state", None)
    if not state or request.args.get("state") != state:
        return "認証状態を確認できません。家計簿画面から接続をやり直してください。", 400
    flow = _gmail_flow(state=state)
    flow.fetch_token(authorization_response=request.url)
    creds = flow.credentials
    GMAIL_TOKEN_PATH.write_text(creds.to_json())
    os.chmod(GMAIL_TOKEN_PATH, 0o600)
    return redirect(url_for("index", gmail_connected="1"))


@app.post("/api/gmail/sync")
def api_gmail_sync():
    creds = _gmail_credentials()
    if not creds:
        return jsonify({"error": "Gmailが未接続です。"}), 400
    from googleapiclient.discovery import build
    body = request.get_json(silent=True) or {}
    query = str(body.get("query", "")).strip()
    if not query:
        query = 'from:post_master@netbk.co.jp subject:"ご利用のお知らせ" OR from:googleplay-noreply@google.com subject:"ご注文明細" OR from:noreply@nsp.mdj.jp subject:"ご注文ありがとうございます" newer_than:90d'
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    page_token = None
    message_ids: list[str] = []
    while len(message_ids) < 200:
        result = service.users().messages().list(
            userId="me", q=query, maxResults=min(100, 200 - len(message_ids)), pageToken=page_token
        ).execute()
        message_ids.extend(m["id"] for m in result.get("messages", []))
        page_token = result.get("nextPageToken")
        if not page_token:
            break
    candidates = []
    category_rules = storage.list_rules()
    for message_id in message_ids:
        message = service.users().messages().get(
            userId="me", id=message_id, format="full"
        ).execute()
        parsed = gmail_import.parse_message(message)
        if parsed:
            parsed["category"] = csv_parser.guess_category(
                parsed["description"], is_income=False, rules=category_rules
            )
            candidates.append(parsed)
    new_count = storage.save_mail_candidates(candidates)
    return jsonify({"searched": len(message_ids), "parsed": len(candidates), "new_candidates": new_count})


@app.get("/api/gmail/candidates")
def api_gmail_candidates():
    return jsonify({"candidates": storage.list_mail_candidates()})


@app.post("/api/gmail/candidates/<int:candidate_id>/import")
def api_import_gmail_candidate(candidate_id: int):
    candidate = storage.get_mail_candidate(candidate_id)
    if not candidate or candidate["status"] != "pending":
        return jsonify({"error": "取引候補が見つからないか、処理済みです。"}), 404
    body = request.get_json(silent=True) or {}
    tx_date = str(body.get("tx_date", candidate["tx_date"]))
    description = str(body.get("description", candidate["description"])).strip()
    category = str(body.get("category", candidate["category"])).strip() or "未分類"
    try:
        amount = int(body.get("amount", candidate["amount"]))
        date.fromisoformat(tx_date)
    except (ValueError, TypeError):
        return jsonify({"error": "日付または金額を確認してください。"}), 400
    if amount < 0 or not description:
        return jsonify({"error": "内容と金額を確認してください。"}), 400
    tx = {
        "tx_date": tx_date, "description": description, "category": category,
        "inflow": 0, "outflow": amount, "account_name": candidate["account_name"],
        "memo": "Gmailから取り込み", "tx_hash": candidate["imported_tx_hash"],
    }
    storage.insert_transactions(
        filename=f"Gmail: {candidate['subject'][:80]}",
        account_name=candidate["account_name"], transactions=[tx], deduplicate=True,
    )
    storage.update_mail_candidate(candidate_id, tx_date=tx_date, description=description,
                                  amount=amount, category=category, status="imported")
    return jsonify({"status": "ok", "affected_month": tx_date[:7]})


@app.post("/api/gmail/candidates/<int:candidate_id>/dismiss")
def api_dismiss_gmail_candidate(candidate_id: int):
    candidate = storage.get_mail_candidate(candidate_id)
    if not candidate or candidate["status"] != "pending":
        return jsonify({"error": "取引候補が見つからないか、処理済みです。"}), 404
    storage.update_mail_candidate(candidate_id, tx_date=candidate["tx_date"],
                                  description=candidate["description"], amount=candidate["amount"],
                                  category=candidate["category"], status="dismissed")
    return jsonify({"status": "ok"})


@app.get("/api/month/<int:year>/<int:month>")
def api_month_detail(year: int, month: int):
    if not (1 <= month <= 12):
        return jsonify({"error": "Invalid month"}), 400
    txs = storage.get_month_transactions(year, month)
    total_in = sum(t["inflow"] for t in txs)
    total_out = sum(t["outflow"] for t in txs)
    return jsonify(
        {
            "year": year,
            "month": month,
            "total_inflow": total_in,
            "total_outflow": total_out,
            "net": total_in - total_out,
            "transactions": txs,
        }
    )


@app.get("/api/export/excel/<int:year>/<int:month>")
def api_export_excel(year: int, month: int):
    if not (1 <= month <= 12):
        return jsonify({"error": "Invalid month"}), 400
    start_weekday = int(request.args.get("start_weekday", 6))
    if start_weekday not in (0, 6):
        start_weekday = 6

    txs = storage.get_month_transactions(year, month)
    xlsx_bytes = excel_builder.build_month_workbook_bytes(
        year, month, txs, start_weekday=start_weekday
    )

    filename = f"kakeibo_{year:04d}-{month:02d}.xlsx"
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (EXPORTS_DIR / filename).write_bytes(xlsx_bytes)

    return send_file(
        io.BytesIO(xlsx_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename,
    )


@app.get("/api/export/firefly-csv/<int:year>/<int:month>")
def api_export_firefly_csv(year: int, month: int):
    if not (1 <= month <= 12):
        return jsonify({"error": "Invalid month"}), 400
    txs = storage.get_month_transactions(year, month)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["date", "description", "amount", "type", "category", "source_account", "notes"])
    for t in txs:
        if t["outflow"] > 0:
            writer.writerow([t["tx_date"], t["description"], -t["outflow"], "withdrawal", t["category"], t["account_name"], t["memo"]])
        if t["inflow"] > 0:
            writer.writerow([t["tx_date"], t["description"], t["inflow"], "deposit", t["category"], t["account_name"], t["memo"]])
    data = ("\ufeff" + out.getvalue()).encode("utf-8")
    return Response(
        data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=firefly_import_{year:04d}-{month:02d}.csv"},
    )


@app.get("/api/sample-csv")
def api_sample_csv():
    today = date.today()
    ym = f"{today.year:04d}/{today.month:02d}"
    sample = "\n".join(
        [
            "利用日,利用店名・商品名,利用金額,支払方法,メモ",
            f"{ym}/01,セブン-イレブン 東京駅前店,540,1回払い,朝食",
            f"{ym}/01,東京メトロ Suicaチャージ,3000,1回払い,",
            f"{ym}/03,ライフ 大手町店,2840,1回払い,食材まとめ買い",
            f"{ym}/05,スターバックスコーヒー,620,1回払い,",
            f"{ym}/08,AMAZON.CO.JP,4980,1回払い,日用品",
            f"{ym}/10,東京電力エナジーパートナー,7420,1回払い,電気代",
            f"{ym}/12,ユニクロ オンライン,3990,1回払い,",
            f"{ym}/15,給与振込（サンプル）,-280000,返金/入金,サンプル収入",
            f"{ym}/18,マツモトキヨシ,1480,1回払い,医薬品・洗剤",
            f"{ym}/22,サイゼリヤ,1650,1回払い,外食",
        ]
    )
    return Response(
        ("\ufeff" + sample).encode("utf-8"),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=sample_kakeibo.csv"},
    )


@app.patch("/api/transactions/<int:tx_id>")
def api_update_tx(tx_id: int):
    body = request.get_json(silent=True) or {}
    category = body.get("category", "")
    storage.update_transaction_category(tx_id, category)
    return jsonify({"status": "ok"})


@app.delete("/api/transactions/<int:tx_id>")
def api_delete_tx(tx_id: int):
    storage.delete_transaction(tx_id)
    return jsonify({"status": "ok"})


@app.get("/api/batches")
def api_batches():
    return jsonify({"batches": storage.list_batches()})


@app.delete("/api/batches/<int:batch_id>")
def api_delete_batch(batch_id: int):
    storage.delete_batch(batch_id)
    return jsonify({"status": "ok"})


@app.post("/api/clear")
def api_clear():
    storage.clear_all()
    return jsonify({"status": "ok"})


@app.get("/api/rules")
def api_get_rules():
    return jsonify({"rules": storage.list_rules_full()})


@app.post("/api/rules")
def api_add_rule():
    body = request.get_json(silent=True) or {}
    try:
        storage.add_rule(body.get("keyword", ""), body.get("category", ""))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"status": "ok"})


@app.delete("/api/rules/<int:rule_id>")
def api_delete_rule(rule_id: int):
    storage.delete_rule(rule_id)
    return jsonify({"status": "ok"})
