"""SQLite persistence for imported transactions, batches, and category rules."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from app.csv_parser import DEFAULT_CATEGORY_RULES

DATA_DIR = Path(os.environ.get("DATA_DIR", "/app/data"))
DB_PATH = DATA_DIR / "kakeibo.db"


def get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                account_name TEXT NOT NULL,
                uploaded_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                row_count INTEGER NOT NULL DEFAULT 0,
                inserted_count INTEGER NOT NULL DEFAULT 0,
                skipped_count INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
                tx_date TEXT NOT NULL,
                description TEXT NOT NULL,
                category TEXT NOT NULL,
                inflow INTEGER NOT NULL DEFAULT 0,
                outflow INTEGER NOT NULL DEFAULT 0,
                account_name TEXT NOT NULL DEFAULT '未指定',
                memo TEXT NOT NULL DEFAULT '',
                tx_hash TEXT NOT NULL UNIQUE
            );

            CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(tx_date);

            CREATE TABLE IF NOT EXISTS category_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                keyword TEXT NOT NULL UNIQUE,
                category TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 100
            );

            CREATE TABLE IF NOT EXISTS mail_candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                gmail_message_id TEXT NOT NULL UNIQUE,
                sender TEXT NOT NULL DEFAULT '',
                subject TEXT NOT NULL DEFAULT '',
                tx_date TEXT NOT NULL,
                description TEXT NOT NULL,
                amount INTEGER NOT NULL,
                account_name TEXT NOT NULL DEFAULT 'メール',
                category TEXT NOT NULL DEFAULT '未分類',
                status TEXT NOT NULL DEFAULT 'pending',
                imported_tx_hash TEXT NOT NULL UNIQUE,
                found_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );
            """
        )
        existing = conn.execute("SELECT COUNT(*) FROM category_rules").fetchone()[0]
        if existing == 0:
            conn.executemany(
                "INSERT OR IGNORE INTO category_rules (keyword, category, priority) VALUES (?, ?, ?)",
                [(kw, cat, idx) for idx, (kw, cat) in enumerate(DEFAULT_CATEGORY_RULES)],
            )


def list_rules() -> list[tuple[str, str]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT keyword, category FROM category_rules ORDER BY priority ASC, id ASC"
        ).fetchall()
    return [(r["keyword"], r["category"]) for r in rows]


def list_rules_full() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, keyword, category, priority FROM category_rules ORDER BY priority ASC, id ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def add_rule(keyword: str, category: str) -> None:
    kw = keyword.strip()
    cat = category.strip()
    if not kw or not cat:
        raise ValueError("キーワードとカテゴリは必須です。")
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO category_rules (keyword, category, priority)
            VALUES (?, ?, 10)
            ON CONFLICT(keyword) DO UPDATE SET category = excluded.category, priority = 10
            """,
            (kw, cat),
        )


def delete_rule(rule_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM category_rules WHERE id = ?", (rule_id,))


def insert_transactions(
    filename: str,
    account_name: str,
    transactions: list[dict[str, Any]],
    deduplicate: bool = True,
) -> dict[str, Any]:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO batches (filename, account_name, row_count) VALUES (?, ?, ?)",
            (filename, account_name or "未指定", len(transactions)),
        )
        batch_id = cur.lastrowid
        inserted = 0
        skipped = 0
        for tx in transactions:
            tx_hash = tx["tx_hash"]
            if not deduplicate:
                tx_hash = f"{tx_hash}-{batch_id}-{inserted + skipped}"
            res = conn.execute(
                """
                INSERT OR IGNORE INTO transactions
                (batch_id, tx_date, description, category, inflow, outflow, account_name, memo, tx_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    batch_id,
                    tx["tx_date"],
                    tx["description"],
                    tx["category"],
                    tx["inflow"],
                    tx["outflow"],
                    tx["account_name"],
                    tx["memo"],
                    tx_hash,
                ),
            )
            if res.rowcount == 1:
                inserted += 1
            else:
                skipped += 1
        conn.execute(
            "UPDATE batches SET inserted_count = ?, skipped_count = ? WHERE id = ?",
            (inserted, skipped, batch_id),
        )
    return {
        "batch_id": batch_id,
        "row_count": len(transactions),
        "inserted_count": inserted,
        "skipped_count": skipped,
    }


def save_mail_candidates(candidates: list[dict[str, Any]]) -> int:
    with get_conn() as conn:
        before = conn.total_changes
        conn.executemany(
            """INSERT OR IGNORE INTO mail_candidates
            (gmail_message_id, sender, subject, tx_date, description, amount,
             account_name, category, imported_tx_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(
                c["gmail_message_id"], c.get("sender", ""), c.get("subject", ""),
                c["tx_date"], c["description"], c["amount"], c["account_name"],
                c["category"], c["imported_tx_hash"],
            ) for c in candidates],
        )
        return conn.total_changes - before


def list_mail_candidates() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT mc.*,
                      EXISTS(SELECT 1 FROM transactions t
                             WHERE t.tx_date = mc.tx_date AND t.inflow = 0
                               AND t.outflow = mc.amount) AS possible_duplicate
               FROM mail_candidates mc
               WHERE mc.status = 'pending'
               ORDER BY mc.tx_date DESC, mc.id DESC"""
        ).fetchall()
    return [dict(r) for r in rows]


def get_mail_candidate(candidate_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM mail_candidates WHERE id = ?", (candidate_id,)).fetchone()
    return dict(row) if row else None


def update_mail_candidate(candidate_id: int, *, tx_date: str, description: str,
                          amount: int, category: str, status: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """UPDATE mail_candidates
               SET tx_date = ?, description = ?, amount = ?, category = ?, status = ?
               WHERE id = ?""",
            (tx_date, description, amount, category, status, candidate_id),
        )


def list_batches() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM batches ORDER BY id DESC LIMIT 50"
        ).fetchall()
    return [dict(r) for r in rows]


def delete_batch(batch_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM batches WHERE id = ?", (batch_id,))


def clear_all() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM batches")


def get_months_summary() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT substr(tx_date, 1, 7) AS ym,
                   COUNT(*) AS tx_count,
                   SUM(inflow) AS total_inflow,
                   SUM(outflow) AS total_outflow
            FROM transactions
            GROUP BY ym
            ORDER BY ym DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_month_transactions(year: int, month: int) -> list[dict[str, Any]]:
    prefix = f"{year:04d}-{month:02d}-"
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, batch_id, tx_date, description, category, inflow, outflow, account_name, memo
            FROM transactions
            WHERE tx_date LIKE ?
            ORDER BY tx_date ASC, id ASC
            """,
            (prefix + "%",),
        ).fetchall()
    return [dict(r) for r in rows]


def update_transaction_category(tx_id: int, category: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE transactions SET category = ? WHERE id = ?",
            (category.strip() or "その他", tx_id),
        )


def delete_transaction(tx_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
