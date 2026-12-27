"""Read narrowly queried Gmail messages and turn supported notices into candidates."""

from __future__ import annotations

import base64
import html
import re
from html.parser import HTMLParser
from typing import Any


def _decode_part(part: dict[str, Any]) -> str:
    data = part.get("body", {}).get("data")
    if not data:
        return ""
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    content_type = next((h.get("value", "") for h in part.get("headers", [])
                         if h.get("name", "").lower() == "content-type"), "")
    charset = re.search(r"charset=['\"]?([^; '\"]+)", content_type, re.IGNORECASE)
    try:
        return raw.decode(charset.group(1) if charset else "utf-8", errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


class _TextFromHtml(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"br", "p", "div", "tr", "li"}:
            self.parts.append("\n")


def message_text(payload: dict[str, Any]) -> str:
    chunks: list[str] = []
    html_chunks: list[str] = []

    def visit(part: dict[str, Any]) -> None:
        if part.get("mimeType") == "text/plain":
            chunks.append(_decode_part(part))
        elif part.get("mimeType") == "text/html":
            html_chunks.append(_decode_part(part))
        for child in part.get("parts", []):
            visit(child)

    visit(payload)
    if chunks:
        return "\n".join(chunks)
    parser = _TextFromHtml()
    parser.feed(html.unescape("\n".join(html_chunks)))
    return "".join(parser.parts)


def _header(payload: dict[str, Any], name: str) -> str:
    return next((h.get("value", "") for h in payload.get("headers", [])
                 if h.get("name", "").lower() == name.lower()), "")


def parse_message(message: dict[str, Any]) -> dict[str, Any] | None:
    payload = message.get("payload", {})
    subject = _header(payload, "Subject")
    sender = _header(payload, "From")
    body = message_text(payload)
    tx_date = None
    description = ""
    amount = None
    account = "ドコモデビット"

    # Docomo SMTB debit notices contain the confirmed fields used here.
    date_match = re.search(r"利用日時\s*[：:]\s*(\d{4})/(\d{1,2})/(\d{1,2})", body)
    merchant_match = re.search(r"利用加盟店\s*[：:]\s*(.+)", body)
    amount_match = re.search(r"引落金額\s*[：:]\s*([\d,]+)(?:\.\d+)?", body)
    if "デビットカード" in subject and date_match and merchant_match and amount_match:
        y, m, d = map(int, date_match.groups())
        tx_date = f"{y:04d}-{m:02d}-{d:02d}"
        description = merchant_match.group(1).strip()
        amount = int(amount_match.group(1).replace(",", ""))

    # Google Play receipts can report a discount or points separately. Prefer
    # the explicit amount charged to the payment method; keep other cases for review.
    if tx_date is None and "Google Play" in subject and "ご注文明細" in subject:
        order_date = re.search(r"注文日\s*[：:]\s*(\d{4})/(\d{1,2})/(\d{1,2})", body)
        total = re.search(r"合計\s*[：:]\s*[￥¥]\s*([\d,]+)", body)
        if order_date and total:
            y, m, d = map(int, order_date.groups())
            tx_date = f"{y:04d}-{m:02d}-{d:02d}"
            merchant = re.search(r"Google Play での (.+?) からの購入", body)
            description = f"Google Play / {merchant.group(1) if merchant else '購入'}"
            amount = int(total.group(1).replace(",", ""))
            payment_section = body.split("お支払い方法:", 1)[-1].split("Play ポイント", 1)[0]
            paid = re.search(r"[:：]\s*[￥¥]\s*([\d,]+)", payment_section)
            if paid:
                amount = int(paid.group(1).replace(",", ""))
            else:
                description += "（注文合計・支払額を要確認）"
            account = "購入メール"

    # McDonald's mobile-order receipts provide the actual charged total.
    if tx_date is None and "noreply@nsp.mdj.jp" in sender and "ご注文ありがとうございます" in subject:
        order_date = re.search(r"ご注文日時\s*[：:]\s*\|?\s*(\d{4})/(\d{1,2})/(\d{1,2})", body)
        store = re.search(r"店舗名\s*[：:]\s*\|?\s*([^|\n]+)", body)
        billed = re.search(r"ご請求金額\s*[：:]\s*\|?\s*[￥¥]\s*([\d,]+)", body)
        if order_date and store and billed:
            y, m, d = map(int, order_date.groups())
            tx_date = f"{y:04d}-{m:02d}-{d:02d}"
            description = f"マクドナルド / {store.group(1).strip()}"
            amount = int(billed.group(1).replace(",", ""))
            account = "購入メール"

    if not tx_date or not description or amount is None or amount <= 0:
        return None
    return {
        "gmail_message_id": message.get("id", ""),
        "sender": sender,
        "subject": subject,
        "tx_date": tx_date,
        "description": description[:240],
        "amount": amount,
        "account_name": account,
        "category": "未分類",
        "imported_tx_hash": f"gmail:{message.get('id', '')}",
    }


