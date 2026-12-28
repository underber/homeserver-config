"""CSV decoding, header/column auto-detection, and transaction normalization."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date, datetime
from typing import Any

import chardet

DATE_HEADER_HINTS = (
    "利用日", "ご利用日", "取引日", "決済日", "引落日", "日付", "年月日", "発生日",
    "お取引日", "ご決済日", "計上日", "date", "transaction date", "posted date",
)
DESC_HEADER_HINTS = (
    "利用店名", "ご利用店名", "利用先", "摘要", "お取引内容", "取引内容", "内容",
    "明細", "加盟店", "品名", "備考", "お支払先", "description", "merchant", "memo",
)
OUTFLOW_HEADER_HINTS = (
    "出金", "お引出し", "引出", "支出", "支払金額", "お支払金額", "利用金額",
    "ご利用金額", "決済金額", "請求金額", "debit", "outflow", "withdrawal",
)
INFLOW_HEADER_HINTS = (
    "入金", "お預入れ", "預入", "収入", "受取金額", "credit", "inflow", "deposit",
)
AMOUNT_HEADER_HINTS = (
    "金額", "取引金額", "入出金", "利用額", "お取引金額", "amount", "value",
)
CATEGORY_HEADER_HINTS = ("カテゴリ", "費目", "項目", "分類", "category")
TYPE_HEADER_HINTS = ("入出金区分", "取引区分", "区分", "種別", "type")
MEMO_HEADER_HINTS = ("メモ", "備考", "摘要2", "note", "memo")

DEFAULT_CATEGORY_RULES: list[tuple[str, str]] = [
    ("セブン", "食費"),
    ("ローソン", "食費"),
    ("ファミリーマート", "食費"),
    ("ファミマ", "食費"),
    ("ミニストップ", "食費"),
    ("イオン", "食費"),
    ("ライフ", "食費"),
    ("西友", "食費"),
    ("業務スーパー", "食費"),
    ("オーケー", "食費"),
    ("まいばすけっと", "食費"),
    ("成城石井", "食費"),
    ("スーパー", "食費"),
    ("マクドナルド", "外食"),
    ("スターバックス", "外食"),
    ("ドトール", "外食"),
    ("すき家", "外食"),
    ("吉野家", "外食"),
    ("松屋", "外食"),
    ("サイゼリヤ", "外食"),
    ("ガスト", "外食"),
    ("スタバ", "外食"),
    ("カフェ", "外食"),
    ("AMAZON", "日用品・買い物"),
    ("アマゾン", "日用品・買い物"),
    ("楽天", "日用品・買い物"),
    ("ユニクロ", "日用品・買い物"),
    ("無印良品", "日用品・買い物"),
    ("ニトリ", "日用品・買い物"),
    ("ダイソー", "日用品・買い物"),
    ("マツモトキヨシ", "日用品・買い物"),
    ("ウエルシア", "日用品・買い物"),
    ("ドラッグ", "日用品・買い物"),
    ("薬局", "医療"),
    ("病院", "医療"),
    ("クリニック", "医療"),
    ("歯科", "医療"),
    ("JR", "交通費"),
    ("SUICA", "交通費"),
    ("PASMO", "交通費"),
    ("ICOCA", "交通費"),
    ("ETC", "交通費"),
    ("ENEOS", "交通費"),
    ("出光", "交通費"),
    ("タクシー", "交通費"),
    ("東京電力", "水道・光熱費"),
    ("関西電力", "水道・光熱費"),
    ("東京ガス", "水道・光熱費"),
    ("水道", "水道・光熱費"),
    ("電気", "水道・光熱費"),
    ("ガス", "水道・光熱費"),
    ("NTT", "通信費"),
    ("ドコモ", "通信費"),
    ("DOCOMO", "通信費"),
    ("AU", "通信費"),
    ("KDDI", "通信費"),
    ("ソフトバンク", "通信費"),
    ("SOFTBANK", "通信費"),
    ("UQ", "通信費"),
    ("Y!MOBILE", "通信費"),
    ("NETFLIX", "サブスク・娯楽"),
    ("SPOTIFY", "サブスク・娯楽"),
    ("APPLE", "サブスク・娯楽"),
    ("GOOGLE", "サブスク・娯楽"),
    ("YOUTUBE", "サブスク・娯楽"),
    ("STEAM", "サブスク・娯楽"),
    ("給与", "給与・収入"),
    ("賞与", "給与・収入"),
    ("利息", "給与・収入"),
    ("配当", "給与・収入"),
    ("キャッシュバック", "給与・収入"),
    ("家賃", "住居費"),
    ("管理費", "住居費"),
]

_FW_TRANS = str.maketrans("０１２３４５６７８９－−ー．，／", "0123456789---.,/")


def decode_csv_bytes(raw: bytes) -> tuple[str, str]:
    """Decode CSV bytes trying Japanese and UTF encodings."""
    for enc in ("utf-8-sig", "cp932", "utf-8", "euc_jp"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    detected = chardet.detect(raw)
    enc = detected.get("encoding") or "utf-8"
    return raw.decode(enc, errors="replace"), enc


def _detect_delimiter(text: str) -> str:
    lines = [ln for ln in text.splitlines()[:20] if ln.strip()]
    sample = "\n".join(lines)
    if sample.count("\t") > sample.count(","):
        return "\t"
    return ","


def _normalize_header(cell: str) -> str:
    return re.sub(r"[\s　_\-（）()]", "", cell).lower()


def _match_hint(cell: str, hints: tuple[str, ...]) -> bool:
    norm = _normalize_header(cell)
    if not norm:
        return False
    for hint in hints:
        if _normalize_header(hint) in norm:
            return True
    return False


def parse_date(val: str) -> str | None:
    """Parse common Japanese/ISO date formats into YYYY-MM-DD."""
    s = (val or "").strip().translate(_FW_TRANS)
    if not s:
        return None
    # Strip trailing time or weekday like "2026/11/01 (日)" or "2026-11-01 12:00:00"
    s = re.sub(r"\s*[（(][月火水木金土日祝][）)]\s*", "", s)
    s = re.split(r"[\sT]", s)[0].strip()

    # Japanese era formats: 令和6年12月1日, R6.12.01, R06/12/01
    era_m = re.match(r"^(令和|平成|R|H)(\d{1,2})[年./\-](\d{1,2})[月./\-](\d{1,2})日?$", s, re.I)
    if era_m:
        era, y_s, m_s, d_s = era_m.groups()
        base = 2018 if era.upper() in ("R", "令和") else 1988
        try:
            return date(base + int(y_s), int(m_s), int(d_s)).isoformat()
        except ValueError:
            return None

    # YYYY年M月D日
    jp_m = re.match(r"^(\d{4})年(\d{1,2})月(\d{1,2})日?$", s)
    if jp_m:
        try:
            return date(int(jp_m.group(1)), int(jp_m.group(2)), int(jp_m.group(3))).isoformat()
        except ValueError:
            return None

    for fmt in ("%Y/%m/%d", "%Y-%m-%d", "%Y.%m.%d", "%Y%m%d", "%y/%m/%d", "%y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parse_amount(val: str) -> int | None:
    """Parse currency string into integer yen (negative if marked minus/triangle)."""
    s = (val or "").strip().translate(_FW_TRANS)
    if not s or s in ("-", "--", "―"):
        return None
    negative = False
    if s.startswith(("▲", "△", "-")) or (s.startswith("(") and s.endswith(")")):
        negative = True
    s = re.sub(r"[¥￥円,\s▲△()+\-]", "", s)
    if not s:
        return None
    try:
        num = int(round(float(s)))
    except ValueError:
        return None
    return -abs(num) if negative else num


def guess_category(
    description: str,
    is_income: bool,
    rules: list[tuple[str, str]] | None = None,
) -> str:
    """Assign a category using keyword rules (case-insensitive substring match)."""
    upper = (description or "").upper()
    active_rules = rules if rules is not None else DEFAULT_CATEGORY_RULES
    for keyword, category in active_rules:
        if keyword.upper() in upper:
            return category
    return "収入・その他" if is_income else "その他"


def _find_header_row(rows: list[list[str]]) -> int:
    best_idx = 0
    best_score = -1
    for idx, row in enumerate(rows[:25]):
        if len([c for c in row if c.strip()]) < 2:
            continue
        score = 0
        has_date = any(_match_hint(c, DATE_HEADER_HINTS) for c in row)
        has_money = any(
            _match_hint(c, OUTFLOW_HEADER_HINTS + INFLOW_HEADER_HINTS + AMOUNT_HEADER_HINTS)
            for c in row
        )
        has_desc = any(_match_hint(c, DESC_HEADER_HINTS) for c in row)
        if has_date:
            score += 4
        if has_money:
            score += 4
        if has_desc:
            score += 3
        score += min(len(row), 10) * 0.1
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def _suggest_mapping(headers: list[str]) -> dict[str, Any]:
    date_col = None
    desc_col = None
    outflow_col = None
    inflow_col = None
    amount_col = None
    category_col = None
    type_col = None
    memo_col = None

    for i, h in enumerate(headers):
        if date_col is None and _match_hint(h, DATE_HEADER_HINTS):
            date_col = i
        elif outflow_col is None and _match_hint(h, OUTFLOW_HEADER_HINTS):
            outflow_col = i
        elif inflow_col is None and _match_hint(h, INFLOW_HEADER_HINTS):
            inflow_col = i
        elif amount_col is None and _match_hint(h, AMOUNT_HEADER_HINTS):
            amount_col = i
        elif desc_col is None and _match_hint(h, DESC_HEADER_HINTS):
            desc_col = i
        elif category_col is None and _match_hint(h, CATEGORY_HEADER_HINTS):
            category_col = i
        elif type_col is None and _match_hint(h, TYPE_HEADER_HINTS):
            type_col = i
        elif memo_col is None and _match_hint(h, MEMO_HEADER_HINTS):
            memo_col = i

    # Infer sign mode for single amount column
    sign_mode = "income_positive"
    if outflow_col is not None or inflow_col is not None:
        sign_mode = "separate"
    elif amount_col is not None:
        h_norm = _normalize_header(headers[amount_col])
        if any(k in h_norm for k in ("利用", "支払", "決済", "請求", "支出")):
            sign_mode = "expense_positive"
        elif type_col is not None:
            sign_mode = "type_column"
        else:
            sign_mode = "expense_positive"

    return {
        "date_col": date_col,
        "desc_col": desc_col,
        "outflow_col": outflow_col,
        "inflow_col": inflow_col,
        "amount_col": amount_col,
        "category_col": category_col,
        "type_col": type_col,
        "memo_col": memo_col,
        "sign_mode": sign_mode,
    }


def inspect_csv(raw: bytes) -> dict[str, Any]:
    """Inspect uploaded CSV and return encoding, header row, mapping, and preview rows."""
    text, encoding = decode_csv_bytes(raw)
    delimiter = _detect_delimiter(text)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    header_row = _find_header_row(rows) if rows else 0
    headers = [c.strip() for c in rows[header_row]] if header_row < len(rows) else []
    mapping = _suggest_mapping(headers)

    # Check data rows to refine sign_mode if single amount column has negative values
    data_rows = [r for r in rows[header_row + 1 :] if any(c.strip() for c in r)]
    if mapping["sign_mode"] == "expense_positive" and mapping["amount_col"] is not None:
        col = mapping["amount_col"]
        vals = [parse_amount(r[col]) for r in data_rows[:30] if col < len(r)]
        vals = [v for v in vals if v is not None and v != 0]
        if any(v < 0 for v in vals) and any(v > 0 for v in vals):
            mapping["sign_mode"] = "income_positive"

    preview_rows = data_rows[:8]
    return {
        "encoding": encoding,
        "delimiter": delimiter,
        "header_row": header_row,
        "headers": headers,
        "mapping": mapping,
        "preview_rows": preview_rows,
        "total_data_rows": len(data_rows),
    }


def parse_transactions(
    raw: bytes,
    account_name: str = "",
    mapping: dict[str, Any] | None = None,
    rules: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Parse CSV bytes into normalized transaction dicts with deterministic hashes."""
    info = inspect_csv(raw)
    text, encoding = decode_csv_bytes(raw)
    rows = list(csv.reader(io.StringIO(text), delimiter=info["delimiter"]))

    cfg = dict(info["mapping"])
    if mapping:
        cfg.update({k: v for k, v in mapping.items() if v is not None})
    header_row = int(cfg.get("header_row", info["header_row"]))

    date_col = cfg.get("date_col")
    if date_col is None:
        raise ValueError("日付列を検出できませんでした。列指定を確認してください。")

    desc_col = cfg.get("desc_col")
    outflow_col = cfg.get("outflow_col")
    inflow_col = cfg.get("inflow_col")
    amount_col = cfg.get("amount_col")
    category_col = cfg.get("category_col")
    type_col = cfg.get("type_col")
    memo_col = cfg.get("memo_col")
    sign_mode = cfg.get("sign_mode") or "expense_positive"

    if outflow_col is None and inflow_col is None and amount_col is None:
        raise ValueError("金額列（または出金・入金列）を検出できませんでした。")

    def cell(row: list[str], idx: int | None) -> str:
        if idx is None or idx < 0 or idx >= len(row):
            return ""
        return row[idx].strip()

    transactions: list[dict[str, Any]] = []
    skipped_rows = 0
    seen_seq: dict[tuple[str, str, int, int, str], int] = {}

    for row in rows[header_row + 1 :]:
        if not any(c.strip() for c in row):
            continue
        tx_date = parse_date(cell(row, date_col))
        if not tx_date:
            skipped_rows += 1
            continue

        inflow = 0
        outflow = 0

        if sign_mode == "separate" or ((outflow_col is not None or inflow_col is not None) and amount_col is None):
            o_val = parse_amount(cell(row, outflow_col))
            i_val = parse_amount(cell(row, inflow_col))
            if o_val is not None:
                outflow = abs(o_val)
            if i_val is not None:
                inflow = abs(i_val)
        else:
            amt = parse_amount(cell(row, amount_col))
            if amt is None:
                skipped_rows += 1
                continue
            if sign_mode == "type_column" and type_col is not None:
                t_val = cell(row, type_col)
                if any(k in t_val for k in ("入", "預", "credit", "income")):
                    inflow = abs(amt)
                else:
                    outflow = abs(amt)
            elif sign_mode == "income_positive":
                if amt >= 0:
                    inflow = amt
                else:
                    outflow = abs(amt)
            else:  # expense_positive (credit card default)
                if amt >= 0:
                    outflow = amt
                else:
                    inflow = abs(amt)

        if inflow == 0 and outflow == 0:
            skipped_rows += 1
            continue

        description = cell(row, desc_col) or "(摘要なし)"
        memo = cell(row, memo_col)
        raw_cat = cell(row, category_col)
        category = raw_cat or guess_category(description, is_income=(inflow > 0 and outflow == 0), rules=rules)
        acct = account_name.strip() or "未指定"

        sig = (tx_date, description, inflow, outflow, acct)
        seq = seen_seq.get(sig, 0) + 1
        seen_seq[sig] = seq
        hash_input = f"{tx_date}|{description}|{inflow}|{outflow}|{acct}|{seq}"
        tx_hash = hashlib.sha256(hash_input.encode("utf-8")).hexdigest()

        transactions.append(
            {
                "tx_date": tx_date,
                "description": description,
                "category": category,
                "inflow": inflow,
                "outflow": outflow,
                "account_name": acct,
                "memo": memo,
                "tx_hash": tx_hash,
            }
        )

    return {
        "encoding": encoding,
        "header_row": header_row,
        "transactions": transactions,
        "skipped_rows": skipped_rows,
    }
