"""Generate monthly calendar Excel (.xlsx) workbooks from transactions."""

from __future__ import annotations

import calendar
import io
from collections import defaultdict
from datetime import date
from typing import Any

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

WEEKDAYS_JA = ["月", "火", "水", "木", "金", "土", "日"]

FONT_FAMILY = "Meiryo UI"
THIN_SIDE = Side(style="thin", color="CBD5E1")
MED_SIDE = Side(style="medium", color="94A3B8")

FILL_TITLE = PatternFill("solid", fgColor="1E293B")
FILL_HEADER = PatternFill("solid", fgColor="334155")
FILL_SUMMARY_BG = PatternFill("solid", fgColor="F8FAFC")
FILL_DAY_NORMAL = PatternFill("solid", fgColor="E2E8F0")
FILL_DAY_SAT = PatternFill("solid", fgColor="DBEAFE")
FILL_DAY_SUN = PatternFill("solid", fgColor="FEE2E2")
FILL_DAY_OUTSIDE = PatternFill("solid", fgColor="F1F5F9")
FILL_WEEK_TOTAL = PatternFill("solid", fgColor="F8FAFC")
FILL_WHITE = PatternFill("solid", fgColor="FFFFFF")
FILL_ZEBRA = PatternFill("solid", fgColor="F8FAFC")

FONT_TITLE = Font(name=FONT_FAMILY, size=14, bold=True, color="FFFFFF")
FONT_HEADER = Font(name=FONT_FAMILY, size=10, bold=True, color="FFFFFF")
FONT_LABEL = Font(name=FONT_FAMILY, size=9, bold=True, color="475569")
FONT_VAL_IN = Font(name=FONT_FAMILY, size=10, bold=True, color="15803D")
FONT_VAL_OUT = Font(name=FONT_FAMILY, size=10, bold=True, color="B91C1C")
FONT_VAL_NET = Font(name=FONT_FAMILY, size=10, bold=True, color="0F172A")
FONT_DAY_NUM = Font(name=FONT_FAMILY, size=10, bold=True, color="0F172A")
FONT_DAY_SAT = Font(name=FONT_FAMILY, size=10, bold=True, color="1D4ED8")
FONT_DAY_SUN = Font(name=FONT_FAMILY, size=10, bold=True, color="B91C1C")
FONT_DAY_OUTSIDE = Font(name=FONT_FAMILY, size=9, color="94A3B8")
FONT_DETAIL = Font(name=FONT_FAMILY, size=8, color="334155")
FONT_CELL = Font(name=FONT_FAMILY, size=9, color="0F172A")
FONT_CELL_BOLD = Font(name=FONT_FAMILY, size=9, bold=True, color="0F172A")

CURRENCY_FMT = "¥#,##0;-¥#,##0;¥0"
INFLOW_FMT = "+¥#,##0;-¥#,##0;\"\""
OUTFLOW_FMT = "-¥#,##0;+¥#,##0;\"\""


def _box_border(top: Side = THIN_SIDE, bottom: Side = THIN_SIDE, left: Side = THIN_SIDE, right: Side = THIN_SIDE) -> Border:
    return Border(top=top, bottom=bottom, left=left, right=right)


def _truncate(text: str, max_len: int = 13) -> str:
    return text if len(text) <= max_len else text[: max_len - 1] + "…"


def _populate_details_sheet(ws, transactions: list[dict[str, Any]]) -> int:
    """Write the '明細一覧' sheet and return the last data row index (>= 1)."""
    ws.title = "明細一覧"
    headers = ["日付", "曜日", "口座・カード", "内容・摘要", "カテゴリ", "収入", "支出", "メモ"]
    widths = [13, 6, 16, 32, 16, 13, 13, 24]

    for col_idx, (h, w) in enumerate(zip(headers, widths), start=1):
        cell = ws.cell(row=1, column=col_idx, value=h)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = _box_border()
        ws.column_dimensions[get_column_letter(col_idx)].width = w
    ws.row_dimensions[1].height = 24

    for idx, tx in enumerate(transactions, start=2):
        d = date.fromisoformat(tx["tx_date"])
        fill = FILL_WHITE if idx % 2 == 0 else FILL_ZEBRA

        c_date = ws.cell(row=idx, column=1, value=d)
        c_date.number_format = "yyyy/mm/dd"
        c_date.alignment = Alignment(horizontal="center", vertical="center")

        c_wday = ws.cell(row=idx, column=2, value=WEEKDAYS_JA[d.weekday()])
        c_wday.alignment = Alignment(horizontal="center", vertical="center")

        c_acct = ws.cell(row=idx, column=3, value=tx.get("account_name", ""))
        c_desc = ws.cell(row=idx, column=4, value=tx.get("description", ""))
        c_cat = ws.cell(row=idx, column=5, value=tx.get("category", "その他"))

        c_in = ws.cell(row=idx, column=6, value=int(tx.get("inflow", 0) or 0))
        c_in.number_format = "#,##0;;\"\""
        c_in.alignment = Alignment(horizontal="right", vertical="center")

        c_out = ws.cell(row=idx, column=7, value=int(tx.get("outflow", 0) or 0))
        c_out.number_format = "#,##0;;\"\""
        c_out.alignment = Alignment(horizontal="right", vertical="center")

        c_memo = ws.cell(row=idx, column=8, value=tx.get("memo", ""))

        for col_idx in range(1, 9):
            c = ws.cell(row=idx, column=col_idx)
            c.font = FONT_CELL
            c.fill = fill
            c.border = _box_border()
            if col_idx in (3, 4, 5, 8):
                c.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[idx].height = 20

    last_row = max(1, len(transactions) + 1)
    total_row = last_row + 1
    ws.cell(row=total_row, column=1, value="合計").font = FONT_CELL_BOLD
    for col_idx in range(1, 9):
        c = ws.cell(row=total_row, column=col_idx)
        c.fill = FILL_SUMMARY_BG
        c.border = _box_border(top=MED_SIDE, bottom=MED_SIDE)
        if col_idx != 1:
            c.font = FONT_CELL_BOLD

    if transactions:
        c_sum_in = ws.cell(row=total_row, column=6, value=f"=SUM(F2:F{last_row})")
        c_sum_out = ws.cell(row=total_row, column=7, value=f"=SUM(G2:G{last_row})")
    else:
        c_sum_in = ws.cell(row=total_row, column=6, value=0)
        c_sum_out = ws.cell(row=total_row, column=7, value=0)
    c_sum_in.number_format = CURRENCY_FMT
    c_sum_out.number_format = CURRENCY_FMT

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:H{last_row}"
    ws.views.sheetView[0].showGridLines = True
    return last_row


def _populate_summary_sheet(
    ws,
    year: int,
    month: int,
    transactions: list[dict[str, Any]],
    last_detail_row: int,
) -> None:
    """Write '日別・カテゴリ集計' sheet with formulas and category chart."""
    ws.title = "日別・カテゴリ集計"
    days_in_month = calendar.monthrange(year, month)[1]
    detail_end = max(2, last_detail_row)

    # Left table: Daily summary (Cols A..E)
    daily_headers = ["日付", "曜日", "収入", "支出", "累計収支"]
    for idx, h in enumerate(daily_headers, start=1):
        c = ws.cell(row=1, column=idx, value=h)
        c.font = FONT_HEADER
        c.fill = FILL_HEADER
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = _box_border()
    ws.row_dimensions[1].height = 24

    for day in range(1, days_in_month + 1):
        r = day + 1
        d = date(year, month, day)
        c_d = ws.cell(row=r, column=1, value=d)
        c_d.number_format = "mm/dd"
        c_d.alignment = Alignment(horizontal="center", vertical="center")

        c_w = ws.cell(row=r, column=2, value=WEEKDAYS_JA[d.weekday()])
        c_w.alignment = Alignment(horizontal="center", vertical="center")

        if transactions:
            c_in = ws.cell(
                row=r,
                column=3,
                value=f"=SUMIFS(明細一覧!$F$2:$F${detail_end},明細一覧!$A$2:$A${detail_end},A{r})",
            )
            c_out = ws.cell(
                row=r,
                column=4,
                value=f"=SUMIFS(明細一覧!$G$2:$G${detail_end},明細一覧!$A$2:$A${detail_end},A{r})",
            )
        else:
            c_in = ws.cell(row=r, column=3, value=0)
            c_out = ws.cell(row=r, column=4, value=0)

        net_expr = f"=C{r}-D{r}" if r == 2 else f"=E{r-1}+C{r}-D{r}"
        c_net = ws.cell(row=r, column=5, value=net_expr)

        for col_idx, fmt in ((3, "#,##0;;\"\""), (4, "#,##0;;\"\""), (5, CURRENCY_FMT)):
            cell = ws.cell(row=r, column=col_idx)
            cell.number_format = fmt
            cell.alignment = Alignment(horizontal="right", vertical="center")

        fill = FILL_DAY_SUN if d.weekday() == 6 else (FILL_DAY_SAT if d.weekday() == 5 else FILL_WHITE)
        for col_idx in range(1, 6):
            cell = ws.cell(row=r, column=col_idx)
            cell.font = FONT_CELL
            cell.fill = fill
            cell.border = _box_border()
        ws.row_dimensions[r].height = 19

    # Daily total row
    tot_r = days_in_month + 2
    ws.cell(row=tot_r, column=1, value="月合計").font = FONT_CELL_BOLD
    ws.cell(row=tot_r, column=3, value=f"=SUM(C2:C{days_in_month+1})").number_format = CURRENCY_FMT
    ws.cell(row=tot_r, column=4, value=f"=SUM(D2:D{days_in_month+1})").number_format = CURRENCY_FMT
    ws.cell(row=tot_r, column=5, value=f"=C{tot_r}-D{tot_r}").number_format = CURRENCY_FMT
    for col_idx in range(1, 6):
        c = ws.cell(row=tot_r, column=col_idx)
        c.font = FONT_CELL_BOLD
        c.fill = FILL_SUMMARY_BG
        c.border = _box_border(top=MED_SIDE, bottom=MED_SIDE)

    # Right table: Category summary (Cols G..J)
    cat_totals: dict[str, int] = defaultdict(int)
    for tx in transactions:
        out_val = int(tx.get("outflow", 0) or 0)
        if out_val > 0:
            cat_totals[tx.get("category") or "その他"] += out_val
    categories = [k for k, _ in sorted(cat_totals.items(), key=lambda x: -x[1])] or ["その他"]

    cat_headers = ["カテゴリ", "件数", "支出合計", "割合"]
    for offset, h in enumerate(cat_headers):
        col = 7 + offset
        c = ws.cell(row=1, column=col, value=h)
        c.font = FONT_HEADER
        c.fill = FILL_HEADER
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = _box_border()

    cat_end = 1 + len(categories)
    cat_tot_row = cat_end + 1
    for i, cat in enumerate(categories):
        r = 2 + i
        ws.cell(row=r, column=7, value=cat).alignment = Alignment(horizontal="left", vertical="center")
        if transactions:
            ws.cell(
                row=r,
                column=8,
                value=f'=COUNTIFS(明細一覧!$E$2:$E${detail_end},G{r},明細一覧!$G$2:$G${detail_end},">0")',
            ).number_format = "#,##0"
            ws.cell(
                row=r,
                column=9,
                value=f"=SUMIF(明細一覧!$E$2:$E${detail_end},G{r},明細一覧!$G$2:$G${detail_end})",
            ).number_format = CURRENCY_FMT
            ws.cell(row=r, column=10, value=f"=IF(I${cat_tot_row}=0,0,I{r}/I${cat_tot_row})").number_format = "0.0%"
        else:
            ws.cell(row=r, column=8, value=0)
            ws.cell(row=r, column=9, value=0).number_format = CURRENCY_FMT
            ws.cell(row=r, column=10, value=0).number_format = "0.0%"

        for col in range(7, 11):
            c = ws.cell(row=r, column=col)
            c.font = FONT_CELL
            c.fill = FILL_WHITE
            c.border = _box_border()
            if col >= 8:
                c.alignment = Alignment(horizontal="right", vertical="center")

    ws.cell(row=cat_tot_row, column=7, value="合計")
    ws.cell(row=cat_tot_row, column=8, value=f"=SUM(H2:H{cat_end})").number_format = "#,##0"
    ws.cell(row=cat_tot_row, column=9, value=f"=SUM(I2:I{cat_end})").number_format = CURRENCY_FMT
    ws.cell(row=cat_tot_row, column=10, value=f"=SUM(J2:J{cat_end})").number_format = "0.0%"
    for col in range(7, 11):
        c = ws.cell(row=cat_tot_row, column=col)
        c.font = FONT_CELL_BOLD
        c.fill = FILL_SUMMARY_BG
        c.border = _box_border(top=MED_SIDE, bottom=MED_SIDE)

    # Column widths
    for col, w in ((1, 10), (2, 6), (3, 13), (4, 13), (5, 14), (6, 3), (7, 18), (8, 8), (9, 14), (10, 9)):
        ws.column_dimensions[get_column_letter(col)].width = w

    if transactions and categories:
        chart = BarChart()
        chart.type = "bar"
        chart.style = 10
        chart.title = f"{year}年{month}月 カテゴリ別支出"
        chart.y_axis.title = "カテゴリ"
        chart.x_axis.title = "金額 (円)"
        data_ref = Reference(ws, min_col=9, min_row=1, max_row=cat_end)
        cats_ref = Reference(ws, min_col=7, min_row=2, max_row=cat_end)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        chart.legend = None
        chart.width = 16
        chart.height = 10
        ws.add_chart(chart, f"G{cat_tot_row + 2}")

    ws.freeze_panes = "A2"


def _add_calendar_sheet(
    wb: Workbook,
    year: int,
    month: int,
    transactions: list[dict[str, Any]],
    last_detail_row: int,
    start_weekday: int = 6,
    sheet_title: str | None = None,
    use_formulas: bool = True,
) -> None:
    ws = wb.active if sheet_title is None else wb.create_sheet()
    ws.title = sheet_title or f"{year}年{month}月 カレンダー"
    ws.views.sheetView[0].showGridLines = True

    # Page setup for clean A4 landscape printing
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1

    # Group transactions by date
    by_date: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for tx in transactions:
        d = date.fromisoformat(tx["tx_date"])
        if d.year == year and d.month == month:
            by_date[d].append(tx)

    # Row 1: Title banner (Cols A..H, where H is 週計)
    ws.merge_cells("A1:H1")
    title_cell = ws.cell(row=1, column=1, value=f"{year}年{month}月 家計簿カレンダー")
    title_cell.font = FONT_TITLE
    title_cell.fill = FILL_TITLE
    title_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    # Row 2: Monthly summary bar
    detail_end = max(2, last_detail_row)
    sum_in_val = sum(int(t.get("inflow", 0) or 0) for t in transactions if t["tx_date"].startswith(f"{year:04d}-{month:02d}-"))
    sum_out_val = sum(int(t.get("outflow", 0) or 0) for t in transactions if t["tx_date"].startswith(f"{year:04d}-{month:02d}-"))
    tx_cnt = sum(len(v) for v in by_date.values())

    summary_items = [
        (1, "月間収入", f"=SUM(明細一覧!F2:F{detail_end})" if (use_formulas and transactions) else sum_in_val, FONT_VAL_IN, CURRENCY_FMT),
        (3, "月間支出", f"=SUM(明細一覧!G2:G{detail_end})" if (use_formulas and transactions) else sum_out_val, FONT_VAL_OUT, CURRENCY_FMT),
        (5, "月間収支", "=B2-D2" if use_formulas else (sum_in_val - sum_out_val), FONT_VAL_NET, CURRENCY_FMT),
        (7, "取引件数", tx_cnt, FONT_VAL_NET, '#,##0"件"'),
    ]
    for col_label, label_text, val_expr, val_font, num_fmt in summary_items:
        lc = ws.cell(row=2, column=col_label, value=label_text)
        lc.font = FONT_LABEL
        lc.fill = FILL_SUMMARY_BG
        lc.alignment = Alignment(horizontal="center", vertical="center")
        lc.border = _box_border()

        vc = ws.cell(row=2, column=col_label + 1, value=val_expr)
        vc.font = val_font
        vc.fill = FILL_SUMMARY_BG
        vc.number_format = num_fmt
        vc.alignment = Alignment(horizontal="right", vertical="center")
        vc.border = _box_border()
    ws.row_dimensions[2].height = 24

    # Row 3: Weekday headers + 週計
    cal = calendar.Calendar(firstweekday=start_weekday)
    weekday_order = list(cal.iterweekdays())
    for idx, wd in enumerate(weekday_order, start=1):
        c = ws.cell(row=3, column=idx, value=WEEKDAYS_JA[wd])
        c.font = FONT_HEADER
        c.fill = FILL_HEADER
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = _box_border()
        ws.column_dimensions[get_column_letter(idx)].width = 21
    wk_hdr = ws.cell(row=3, column=8, value="週計 (収支)")
    wk_hdr.font = FONT_HEADER
    wk_hdr.fill = FILL_HEADER
    wk_hdr.alignment = Alignment(horizontal="center", vertical="center")
    wk_hdr.border = _box_border()
    ws.column_dimensions["H"].width = 16
    ws.row_dimensions[3].height = 22

    # Calendar weeks (each week uses 4 rows: day header, income, expense, top details)
    weeks = cal.monthdatescalendar(year, month)
    cur_row = 4
    for week in weeks:
        r_day = cur_row
        r_in = cur_row + 1
        r_out = cur_row + 2
        r_det = cur_row + 3

        ws.row_dimensions[r_day].height = 18
        ws.row_dimensions[r_in].height = 17
        ws.row_dimensions[r_out].height = 17
        ws.row_dimensions[r_det].height = 54

        for col_idx, d in enumerate(week, start=1):
            in_month = d.year == year and d.month == month
            wd = d.weekday()

            c_day = ws.cell(row=r_day, column=col_idx, value=d.day if in_month else f"{d.month}/{d.day}")
            c_day.alignment = Alignment(horizontal="left", vertical="center")
            if not in_month:
                c_day.font = FONT_DAY_OUTSIDE
                c_day.fill = FILL_DAY_OUTSIDE
            elif wd == 6:
                c_day.font = FONT_DAY_SUN
                c_day.fill = FILL_DAY_SUN
            elif wd == 5:
                c_day.font = FONT_DAY_SAT
                c_day.fill = FILL_DAY_SAT
            else:
                c_day.font = FONT_DAY_NUM
                c_day.fill = FILL_DAY_NORMAL
            c_day.border = _box_border(top=MED_SIDE, bottom=THIN_SIDE, left=MED_SIDE, right=MED_SIDE)

            day_txs = by_date.get(d, []) if in_month else []
            day_in_sum = sum(int(t.get("inflow", 0) or 0) for t in day_txs)
            day_out_sum = sum(int(t.get("outflow", 0) or 0) for t in day_txs)

            if in_month and use_formulas and transactions:
                in_val: Any = f"=SUMIFS(明細一覧!$F$2:$F${detail_end},明細一覧!$A$2:$A${detail_end},DATE({year},{month},{d.day}))"
                out_val: Any = f"=SUMIFS(明細一覧!$G$2:$G${detail_end},明細一覧!$A$2:$A${detail_end},DATE({year},{month},{d.day}))"
            elif in_month:
                in_val = day_in_sum
                out_val = day_out_sum
            else:
                in_val = None
                out_val = None

            c_in = ws.cell(row=r_in, column=col_idx, value=in_val)
            c_in.font = FONT_VAL_IN
            c_in.number_format = INFLOW_FMT
            c_in.alignment = Alignment(horizontal="right", vertical="center")
            c_in.fill = FILL_WHITE if in_month else FILL_DAY_OUTSIDE
            c_in.border = _box_border(top=THIN_SIDE, bottom=THIN_SIDE, left=MED_SIDE, right=MED_SIDE)

            c_out = ws.cell(row=r_out, column=col_idx, value=out_val)
            c_out.font = FONT_VAL_OUT
            c_out.number_format = OUTFLOW_FMT
            c_out.alignment = Alignment(horizontal="right", vertical="center")
            c_out.fill = FILL_WHITE if in_month else FILL_DAY_OUTSIDE
            c_out.border = _box_border(top=THIN_SIDE, bottom=THIN_SIDE, left=MED_SIDE, right=MED_SIDE)

            # Detail snippet
            lines = []
            sorted_txs = sorted(day_txs, key=lambda t: max(int(t.get("outflow", 0) or 0), int(t.get("inflow", 0) or 0)), reverse=True)
            for t in sorted_txs[:3]:
                amt = int(t.get("outflow", 0) or 0)
                prefix = ""
                if amt == 0:
                    amt = int(t.get("inflow", 0) or 0)
                    prefix = "+"
                lines.append(f"・{_truncate(t['description'], 11)} {prefix}¥{amt:,}")
            if len(sorted_txs) > 3:
                lines.append(f"  他 {len(sorted_txs) - 3}件")
            c_det = ws.cell(row=r_det, column=col_idx, value="\n".join(lines) if in_month else "")
            c_det.font = FONT_DETAIL
            c_det.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            c_det.fill = FILL_WHITE if in_month else FILL_DAY_OUTSIDE
            c_det.border = _box_border(top=THIN_SIDE, bottom=MED_SIDE, left=MED_SIDE, right=MED_SIDE)

        # Weekly summary column H
        c_wk_hdr = ws.cell(row=r_day, column=8, value="週計")
        c_wk_hdr.font = FONT_LABEL
        c_wk_hdr.fill = FILL_WEEK_TOTAL
        c_wk_hdr.alignment = Alignment(horizontal="center", vertical="center")
        c_wk_hdr.border = _box_border(top=MED_SIDE, bottom=THIN_SIDE, left=MED_SIDE, right=MED_SIDE)

        c_wk_in = ws.cell(row=r_in, column=8, value=f"=SUM(A{r_in}:G{r_in})")
        c_wk_in.font = FONT_VAL_IN
        c_wk_in.number_format = INFLOW_FMT
        c_wk_in.fill = FILL_WEEK_TOTAL
        c_wk_in.alignment = Alignment(horizontal="right", vertical="center")
        c_wk_in.border = _box_border(top=THIN_SIDE, bottom=THIN_SIDE, left=MED_SIDE, right=MED_SIDE)

        c_wk_out = ws.cell(row=r_out, column=8, value=f"=SUM(A{r_out}:G{r_out})")
        c_wk_out.font = FONT_VAL_OUT
        c_wk_out.number_format = OUTFLOW_FMT
        c_wk_out.fill = FILL_WEEK_TOTAL
        c_wk_out.alignment = Alignment(horizontal="right", vertical="center")
        c_wk_out.border = _box_border(top=THIN_SIDE, bottom=THIN_SIDE, left=MED_SIDE, right=MED_SIDE)

        c_wk_net = ws.cell(row=r_det, column=8, value=f"=H{r_in}-H{r_out}")
        c_wk_net.font = FONT_VAL_NET
        c_wk_net.number_format = CURRENCY_FMT
        c_wk_net.fill = FILL_WEEK_TOTAL
        c_wk_net.alignment = Alignment(horizontal="right", vertical="center")
        c_wk_net.border = _box_border(top=THIN_SIDE, bottom=MED_SIDE, left=MED_SIDE, right=MED_SIDE)

        cur_row += 4

    ws.freeze_panes = "A4"


def build_month_workbook_bytes(
    year: int,
    month: int,
    transactions: list[dict[str, Any]],
    start_weekday: int = 6,
) -> bytes:
    """Build a complete monthly calendar Excel workbook and return bytes."""
    wb = Workbook()
    ws_cal = wb.active
    ws_details = wb.create_sheet()
    last_detail_row = _populate_details_sheet(ws_details, transactions)

    # Populate calendar onto first sheet
    ws_cal.title = f"{year}年{month}月 カレンダー"
    # Reuse helper by temporarily targeting ws_cal via sheet_title=None
    _add_calendar_sheet(
        wb,
        year,
        month,
        transactions,
        last_detail_row,
        start_weekday=start_weekday,
        sheet_title=None,
        use_formulas=True,
    )

    ws_summary = wb.create_sheet()
    _populate_summary_sheet(ws_summary, year, month, transactions, last_detail_row)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
