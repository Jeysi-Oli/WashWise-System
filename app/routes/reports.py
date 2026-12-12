"""
MODULE: app/routes/reports.py
DESCRIPTION: Generate role-scoped operational reports, Staff shift sales
             remittance views, auto-formatted Excel (.xlsx) workbooks via
             openpyxl, and Excel-safe CSV exports synced to PHT (+08:00).
"""

import csv
import io
import json
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from flask import (
    Blueprint,
    Response,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.db import get_db_cursor
from app.utils import login_required

logger = logging.getLogger(__name__)

bp = Blueprint("reports", __name__)

# Philippine Standard Time (UTC+8) — matches app/db.py session time_zone = '+08:00'
PHT = timezone(timedelta(hours=8))

VALID_TABS = ("sales", "orders", "sms", "audit")
ALLOWED_EXPORT_FORMATS = frozenset({"xlsx", "csv"})
ALLOWED_PAYMENT_FILTERS = frozenset({"all", "cash", "gcash"})
ALLOWED_ORDER_STATUSES = frozenset(
    {"all", "pending", "in process", "ready", "completed", "cancelled", "voided"}
)
ALLOWED_SMS_STATUSES = frozenset({"all", "sent", "failed"})
ALLOWED_AUDIT_ENTITIES = frozenset(
    {
        "all",
        "auth",
        "biometrics",
        "customers",
        "orders",
        "payments",
        "reports",
        "services",
        "settings",
        "users",
    }
)

CENT = Decimal("0.01")
REPORT_ROW_LIMIT = 500
EXPORT_ROW_LIMIT = 10000
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _get_client_ip() -> str:
    """Returns the client IP address for security audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


def _get_actor_display_name() -> str:
    """Returns the currently signed-in user's full name for report headers and logs."""
    first = (session.get("first_name") or "").strip()
    last = (session.get("last_name") or "").strip()
    full_name = " ".join(part for part in (first, last) if part)
    return full_name or session.get("role", "Staff")


def _log_audit(
    action: str,
    status: str = "success",
    details: str = "",
    entity_id=None,
) -> None:
    """Records report export and RBAC security events in the audit_log table."""
    actor_id = session.get("user_id")
    ip = _get_client_ip()
    ua = (
        request.user_agent.string[:255]
        if request.user_agent and request.user_agent.string
        else None
    )

    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO audit_log
                (user_id, action, entity_type, entity_id, ip_address, user_agent, new_values)
                VALUES (%s, %s, 'reports', %s, %s, %s, %s)
                """,
                (
                    actor_id,
                    action[:50],
                    entity_id,
                    ip,
                    ua,
                    json.dumps({"status": status, "details": details}),
                ),
            )
    except Exception as exc:
        logger.error("[AUDIT LOG] Failed to record report action '%s': %s", action, exc)


def _parse_iso_date(raw_date: str) -> str:
    """Validates a YYYY-MM-DD query string and returns it cleanly, or '' if invalid."""
    cleaned = (raw_date or "").strip()
    if not cleaned:
        return ""
    try:
        datetime.strptime(cleaned, "%Y-%m-%d")
        return cleaned
    except ValueError:
        return ""


def _pht_date_bounds(
    start_date: str, end_date: str
) -> tuple[str | None, str | None]:
    """
    Converts inclusive YYYY-MM-DD dates into index-friendly PHT (+08:00) SQL
    range boundaries that align directly with app/db.py's session timezone lock:
    - start_bound: inclusive lower bound (>= 'YYYY-MM-DD 00:00:00')
    - end_bound_exclusive: exclusive upper bound (< 'NEXT_DAY 00:00:00')
    """
    start_bound = None
    end_bound_exclusive = None

    if start_date:
        start_bound = f"{start_date} 00:00:00"

    if end_date:
        end_d = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)
        end_bound_exclusive = end_d.strftime("%Y-%m-%d 00:00:00")

    return start_bound, end_bound_exclusive


def _parse_report_filters(is_owner: bool) -> dict:
    """
    Extracts and normalizes active tab, date range, and tab-specific filters
    from request.args. Strictly locks Staff accounts to the 'sales' tab and
    automatically swaps dates if start_date > end_date.
    """
    tab = (request.args.get("tab") or "sales").strip().lower()
    if not is_owner or tab not in VALID_TABS:
        tab = "sales"

    start_date = _parse_iso_date(request.args.get("start_date", ""))
    end_date = _parse_iso_date(request.args.get("end_date", ""))

    if start_date and end_date and start_date > end_date:
        start_date, end_date = end_date, start_date

    method = (request.args.get("method") or "all").strip().lower()
    if method not in ALLOWED_PAYMENT_FILTERS:
        method = "all"

    order_status = (request.args.get("order_status") or "all").strip().lower()
    if order_status not in ALLOWED_ORDER_STATUSES:
        order_status = "all"

    sms_status = (request.args.get("sms_status") or "all").strip().lower()
    if sms_status not in ALLOWED_SMS_STATUSES:
        sms_status = "all"

    audit_entity = (request.args.get("audit_entity") or "all").strip().lower()
    if audit_entity not in ALLOWED_AUDIT_ENTITIES:
        audit_entity = "all"

    return {
        "tab": tab,
        "start_date": start_date,
        "end_date": end_date,
        "method": method,
        "order_status": order_status,
        "sms_status": sms_status,
        "audit_entity": audit_entity,
    }


def _format_date_range_label(start_date: str, end_date: str) -> str:
    """Formats selected ISO dates into a clean label for print/PDF and Excel headers."""
    if not start_date and not end_date:
        return "All Recorded Dates"

    def _pretty(iso_str: str) -> str:
        return datetime.strptime(iso_str, "%Y-%m-%d").strftime("%b %d, %Y")

    if start_date and end_date:
        if start_date == end_date:
            return _pretty(start_date)
        return f"{_pretty(start_date)} – {_pretty(end_date)}"
    if start_date:
        return f"From {_pretty(start_date)}"
    return f"Up to {_pretty(end_date)}"


def _build_report_metadata(
    active_tab: str, filters: dict, is_owner: bool, actor_name: str
) -> dict:
    """Builds official business letterhead metadata for Print/PDF and Excel exports."""
    if not is_owner:
        title = "Staff Shift Sales Report"
        scope_label = f"Personal Shift Collections — {actor_name}"
    elif active_tab == "sales":
        title = "Shop-Wide Sales Report"
        scope_label = "All Cashiers (BM's Laundry Shop)"
    elif active_tab == "orders":
        title = "Order Lifecycle Report"
        scope_label = "Shop-Wide Laundry Tickets"
    elif active_tab == "sms":
        title = "SMS Dispatch Logs Report"
        scope_label = "Manual & Automated Notifications"
    else:
        title = "Security Audit Trail Report"
        scope_label = "System-Wide Activity & RBAC Log"

    if active_tab == "sales":
        method_labels = {
            "all": "All Payment Methods",
            "cash": "Cash Only",
            "gcash": "GCash Only",
        }
        filter_label = method_labels.get(filters["method"], "All Payment Methods")
    elif active_tab == "orders":
        filter_label = (
            "All Order Statuses"
            if filters["order_status"] == "all"
            else f"Status: {filters['order_status'].title()}"
        )
    elif active_tab == "sms":
        sms_labels = {
            "all": "All Delivery Statuses",
            "sent": "Sent / Delivered Only",
            "failed": "Failed Only",
        }
        filter_label = sms_labels.get(filters["sms_status"], "All Delivery Statuses")
    else:
        filter_label = (
            "All System Modules"
            if filters["audit_entity"] == "all"
            else f"Module: {filters['audit_entity'].title()}"
        )

    return {
        "title": title,
        "scope_label": scope_label,
        "date_range_label": _format_date_range_label(
            filters["start_date"], filters["end_date"]
        ),
        "filter_label": filter_label,
        "prepared_by": actor_name,
        "prepared_role": "Owner" if is_owner else "Staff",
        "generated_at_pht": datetime.now(PHT).strftime("%B %d, %Y %I:%M %p PHT"),
    }


def _sanitize_csv_cell(value) -> str:
    """
    Neutralizes spreadsheet formula injection (CWE-1236) in raw CSV exports
    by prefixing cells starting with formula triggers (=, +, -, @, tab, CR).
    """
    text = "" if value is None else str(value)
    if text and text[0] in CSV_FORMULA_PREFIXES:
        return f"'{text}"
    return text


def _sanitize_excel_text(value) -> str:
    """
    Prevents openpyxl from interpreting untrusted user text starting with '='
    as an executable Excel formula while preserving normal phone/text values.
    """
    text = "" if value is None else str(value)
    if text.startswith(("=", "\t", "\r")):
        return f"'{text}"
    return text


def _normalize_sms_status(raw_status: str) -> str:
    """Maps raw SMS gateway / local SMS status strings into 'sent' or 'failed'."""
    cleaned = (raw_status or "").strip().lower()
    if cleaned in ("failed", "error", "undelivered", "rejected"):
        return "failed"
    return "sent"


def _parse_audit_new_values(raw_val) -> tuple[str, str]:
    """
    Safely parses audit_log.new_values into a human-readable (status, details)
    pair, handling JSON objects, plain text, or NULL values gracefully.
    """
    if not raw_val:
        return "success", "—"

    if isinstance(raw_val, dict):
        parsed = raw_val
    else:
        raw_str = str(raw_val).strip()
        if not raw_str:
            return "success", "—"
        try:
            parsed = json.loads(raw_str)
        except (ValueError, TypeError):
            return "success", raw_str[:240]

    if isinstance(parsed, dict):
        status = str(parsed.get("status") or "success").strip().lower()
        details = str(parsed.get("details") or "").strip()
        if not details:
            compact_parts = [
                f"{k}: {v}"
                for k, v in parsed.items()
                if k != "status" and v not in (None, "")
            ]
            details = " | ".join(compact_parts) if compact_parts else "—"
        return status, details[:240]

    return "success", str(parsed)[:240]


def _format_dt(dt_val) -> str:
    """Formats a PHT datetime value consistently for tables, PDF, Excel, and CSV."""
    if isinstance(dt_val, datetime):
        return dt_val.strftime("%Y-%m-%d %I:%M %p")
    return str(dt_val) if dt_val else "N/A"


def _fetch_sales_report(
    filters: dict,
    staff_user_id: int | None = None,
    row_limit: int = REPORT_ROW_LIMIT,
) -> tuple[list[dict], dict]:
    """
    Queries valid paid sales records (excluding cancelled/voided orders) and
    computes exact Decimal revenue KPIs. When staff_user_id is provided, results
    are strictly scoped to payments collected by that Staff account.
    """
    start_pht, end_pht = _pht_date_bounds(
        filters["start_date"], filters["end_date"]
    )
    where_clauses = [
        "p.payment_status = 'paid'",
        "o.status NOT IN ('cancelled', 'voided')",
    ]
    params: list = []

    if staff_user_id is not None:
        where_clauses.append("p.received_by = %s")
        params.append(staff_user_id)
    if start_pht:
        where_clauses.append("p.paid_at >= %s")
        params.append(start_pht)
    if end_pht:
        where_clauses.append("p.paid_at < %s")
        params.append(end_pht)
    if filters["method"] != "all":
        where_clauses.append("LOWER(p.payment_method) = %s")
        params.append(filters["method"])

    where_sql = " AND ".join(where_clauses)

    with get_db_cursor() as cursor:
        cursor.execute(
            f"""
            SELECT
                p.payment_id,
                p.amount,
                p.payment_method,
                p.transaction_reference,
                p.paid_at,
                o.order_number,
                o.status AS order_status,
                c.first_name,
                c.last_name,
                u.first_name AS cashier_fname,
                u.last_name AS cashier_lname
            FROM payments p
            JOIN orders o     ON p.order_id    = o.order_id
            JOIN customers c  ON o.customer_id = c.customer_id
            LEFT JOIN users u ON p.received_by = u.user_id
            WHERE {where_sql}
            ORDER BY p.paid_at DESC
            LIMIT %s
            """,
            tuple(params + [row_limit]),
        )
        rows = cursor.fetchall()

    total_revenue = Decimal("0.00")
    cash_total = Decimal("0.00")
    gcash_total = Decimal("0.00")

    for row in rows:
        amt = Decimal(str(row.get("amount") or 0)).quantize(CENT, rounding=ROUND_HALF_UP)
        method_clean = (row.get("payment_method") or "cash").strip().lower()
        total_revenue += amt
        if method_clean == "gcash":
            gcash_total += amt
        else:
            cash_total += amt

        row["receipt_code"] = f"PAY-{row['payment_id']}"
        row["amount_dec"] = amt
        row["method_clean"] = method_clean
        row["customer_name"] = f"{row['first_name']} {row['last_name']}".strip()
        row["cashier_name"] = (
            f"{row.get('cashier_fname') or 'Staff'} {row.get('cashier_lname') or ''}"
        ).strip()
        row["paid_at_str"] = _format_dt(row.get("paid_at"))

    summary = {
        "total_revenue": total_revenue,
        "cash_total": cash_total,
        "gcash_total": gcash_total,
        "tx_count": len(rows),
    }
    return rows, summary


def _fetch_order_logs(
    filters: dict, row_limit: int = REPORT_ROW_LIMIT
) -> tuple[list[dict], dict]:
    """Queries full order lifecycle records with itemized service summaries."""
    start_pht, end_pht = _pht_date_bounds(
        filters["start_date"], filters["end_date"]
    )
    where_clauses = ["1 = 1"]
    params: list = []

    if start_pht:
        where_clauses.append("o.created_at >= %s")
        params.append(start_pht)
    if end_pht:
        where_clauses.append("o.created_at < %s")
        params.append(end_pht)
    if filters["order_status"] != "all":
        where_clauses.append("LOWER(o.status) = %s")
        params.append(filters["order_status"])

    where_sql = " AND ".join(where_clauses)

    with get_db_cursor() as cursor:
        cursor.execute(
            f"""
            SELECT
                o.order_id,
                o.order_number,
                o.total_amount,
                o.status,
                o.created_at,
                o.claimed_at,
                c.first_name,
                c.last_name,
                u.first_name AS staff_fname,
                u.last_name AS staff_lname,
                GROUP_CONCAT(DISTINCT oi.service_name ORDER BY oi.service_name SEPARATOR ', ') AS services_summary,
                EXISTS(
                    SELECT 1 FROM payments p
                    WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
                ) AS is_paid
            FROM orders o
            JOIN customers c      ON o.customer_id = c.customer_id
            LEFT JOIN users u     ON o.user_id     = u.user_id
            LEFT JOIN order_items oi ON o.order_id = oi.order_id
            WHERE {where_sql}
            GROUP BY
                o.order_id, o.order_number, o.total_amount, o.status,
                o.created_at, o.claimed_at, c.first_name, c.last_name,
                u.first_name, u.last_name
            ORDER BY o.created_at DESC
            LIMIT %s
            """,
            tuple(params + [row_limit]),
        )
        rows = cursor.fetchall()

    active_cnt = 0
    completed_cnt = 0
    cancelled_cnt = 0
    total_order_amount = Decimal("0.00")

    for row in rows:
        status_clean = (row.get("status") or "pending").strip().lower()
        if status_clean in ("pending", "in process", "ready"):
            active_cnt += 1
        elif status_clean == "completed":
            completed_cnt += 1
        elif status_clean in ("cancelled", "voided"):
            cancelled_cnt += 1

        amt = Decimal(str(row.get("total_amount") or 0)).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        total_order_amount += amt

        row["status_clean"] = status_clean
        row["status_slug"] = status_clean.replace(" ", "-")
        row["customer_name"] = f"{row['first_name']} {row['last_name']}".strip()
        row["staff_name"] = (
            f"{row.get('staff_fname') or 'Staff'} {row.get('staff_lname') or ''}"
        ).strip()
        row["services_summary"] = row.get("services_summary") or "Laundry Service"
        row["amount_dec"] = amt
        row["is_paid_bool"] = bool(row.get("is_paid"))
        row["created_at_str"] = _format_dt(row.get("created_at"))

    summary = {
        "total_orders": len(rows),
        "active_orders": active_cnt,
        "completed_orders": completed_cnt,
        "cancelled_orders": cancelled_cnt,
        "total_order_amount": total_order_amount,
    }
    return rows, summary


def _fetch_sms_logs(
    filters: dict, row_limit: int = REPORT_ROW_LIMIT
) -> tuple[list[dict], dict]:
    """
    Merges manual/templated messages (sms_logs) and automated TextBee pickup
    alerts (sms_notifications) into a single chronological SMS report.
    """
    merged: list[dict] = []
    start_pht, end_pht = _pht_date_bounds(
        filters["start_date"], filters["end_date"]
    )

    date_clauses: list[str] = []
    date_params: list = []
    if start_pht:
        date_clauses.append("src.created_at >= %s")
        date_params.append(start_pht)
    if end_pht:
        date_clauses.append("src.created_at < %s")
        date_params.append(end_pht)
    date_where = f"WHERE {' AND '.join(date_clauses)}" if date_clauses else ""

    with get_db_cursor() as cursor:
        # 1. Manual & templated SMS dispatches from sms_logs
        try:
            cursor.execute(
                f"""
                SELECT
                    src.sms_id,
                    src.recipient_name,
                    src.phone_number,
                    src.message_type,
                    src.message_body,
                    src.delivery_status,
                    src.created_at,
                    o.order_number,
                    u.first_name AS sender_fname,
                    u.last_name AS sender_lname
                FROM sms_logs src
                LEFT JOIN orders o ON src.order_id = o.order_id
                LEFT JOIN users u  ON src.sent_by  = u.user_id
                {date_where}
                ORDER BY src.created_at DESC
                LIMIT %s
                """,
                tuple(date_params + [row_limit]),
            )
            for row in cursor.fetchall():
                norm_status = _normalize_sms_status(row.get("delivery_status"))
                merged.append(
                    {
                        "log_ref": f"SMS-{row['sms_id']}",
                        "source": "Manual",
                        "recipient_name": (row.get("recipient_name") or "Customer").strip(),
                        "phone_number": (row.get("phone_number") or "—").strip(),
                        "order_number": row.get("order_number") or "—",
                        "message_type": (
                            (row.get("message_type") or "custom")
                            .replace("_", " ")
                            .title()
                        ),
                        "message_body": (row.get("message_body") or "").strip(),
                        "status_clean": norm_status,
                        "status_raw": (row.get("delivery_status") or norm_status).upper(),
                        "sent_by": (
                            f"{row.get('sender_fname') or 'Staff'} {row.get('sender_lname') or ''}"
                        ).strip(),
                        "created_at": row.get("created_at"),
                        "created_at_str": _format_dt(row.get("created_at")),
                    }
                )
        except Exception as exc:
            logger.debug("[REPORTS] Skipping sms_logs query: %s", exc)

        # 2. Automated pickup & E-Receipt alerts from sms_notifications
        try:
            cursor.execute(
                f"""
                SELECT
                    src.sms_id,
                    src.recipient_number,
                    src.message_content,
                    src.notification_type,
                    src.philsms_status,
                    src.created_at,
                    o.order_number,
                    c.first_name,
                    c.last_name
                FROM sms_notifications src
                LEFT JOIN orders o    ON src.order_id    = o.order_id
                LEFT JOIN customers c ON src.customer_id = c.customer_id
                {date_where}
                ORDER BY src.created_at DESC
                LIMIT %s
                """,
                tuple(date_params + [row_limit]),
            )
            for row in cursor.fetchall():
                cust_name = (
                    f"{row.get('first_name') or ''} {row.get('last_name') or ''}"
                ).strip() or "Customer"
                norm_status = _normalize_sms_status(row.get("philsms_status"))
                merged.append(
                    {
                        "log_ref": f"AUTO-{row['sms_id']}",
                        "source": "Automated",
                        "recipient_name": cust_name,
                        "phone_number": (row.get("recipient_number") or "—").strip(),
                        "order_number": row.get("order_number") or "—",
                        "message_type": (
                            (row.get("notification_type") or "pickup_alert")
                            .replace("_", " ")
                            .title()
                        ),
                        "message_body": (row.get("message_content") or "").strip(),
                        "status_clean": norm_status,
                        "status_raw": (row.get("philsms_status") or norm_status).upper(),
                        "sent_by": "WashWise Auto-SMS",
                        "created_at": row.get("created_at"),
                        "created_at_str": _format_dt(row.get("created_at")),
                    }
                )
        except Exception as exc:
            logger.debug("[REPORTS] Skipping sms_notifications query: %s", exc)

    if filters["sms_status"] != "all":
        merged = [m for m in merged if m["status_clean"] == filters["sms_status"]]

    merged.sort(key=lambda item: item["created_at"] or datetime.min, reverse=True)
    merged = merged[:row_limit]

    sent_cnt = sum(1 for m in merged if m["status_clean"] == "sent")
    failed_cnt = sum(1 for m in merged if m["status_clean"] == "failed")
    auto_cnt = sum(1 for m in merged if m["source"] == "Automated")

    summary = {
        "total_sms": len(merged),
        "sent_sms": sent_cnt,
        "failed_sms": failed_cnt,
        "auto_sms": auto_cnt,
    }
    return merged, summary


def _fetch_audit_logs(
    filters: dict, row_limit: int = REPORT_ROW_LIMIT
) -> tuple[list[dict], dict]:
    """Queries the security audit_log table and parses structured event details."""
    start_pht, end_pht = _pht_date_bounds(
        filters["start_date"], filters["end_date"]
    )
    where_clauses = ["1 = 1"]
    params: list = []

    if start_pht:
        where_clauses.append("a.created_at >= %s")
        params.append(start_pht)
    if end_pht:
        where_clauses.append("a.created_at < %s")
        params.append(end_pht)
    if filters["audit_entity"] != "all":
        where_clauses.append("LOWER(a.entity_type) = %s")
        params.append(filters["audit_entity"])

    where_sql = " AND ".join(where_clauses)

    with get_db_cursor() as cursor:
        cursor.execute(
            f"""
            SELECT
                a.log_id,
                a.user_id,
                a.action,
                a.entity_type,
                a.entity_id,
                a.new_values,
                a.ip_address,
                a.created_at,
                u.first_name,
                u.last_name,
                u.username,
                u.role
            FROM audit_log a
            LEFT JOIN users u ON a.user_id = u.user_id
            WHERE {where_sql}
            ORDER BY a.created_at DESC, a.log_id DESC
            LIMIT %s
            """,
            tuple(params + [row_limit]),
        )
        rows = cursor.fetchall()

    success_cnt = 0
    flagged_cnt = 0
    actors: set[str] = set()

    for row in rows:
        status, details = _parse_audit_new_values(row.get("new_values"))
        if status in ("failed", "error", "denied", "blocked", "warning"):
            flagged_cnt += 1
            row["status_slug"] = "failed"
        else:
            success_cnt += 1
            row["status_slug"] = "completed"

        actor_name = (
            f"{row.get('first_name') or ''} {row.get('last_name') or ''}"
        ).strip()
        if not actor_name:
            actor_name = row.get("username") or "System"
        actors.add(actor_name)

        row["audit_code"] = f"AUD-{row['log_id']}"
        row["actor_name"] = actor_name
        row["actor_role"] = row.get("role") or "System"
        row["entity_label"] = (row.get("entity_type") or "system").upper()
        row["status_label"] = status.upper()
        row["details_text"] = details
        row["ip_display"] = row.get("ip_address") or "—"
        row["created_at_str"] = _format_dt(row.get("created_at"))

    summary = {
        "total_events": len(rows),
        "success_events": success_cnt,
        "flagged_events": flagged_cnt,
        "unique_actors": len(actors),
    }
    return rows, summary


# ==============================================================================
# AUTO-FORMATTED EXCEL (.XLSX) GENERATOR VIA OPENPYXL
# ==============================================================================

def _build_excel_workbook(
    active_tab: str,
    rows: list[dict],
    summary: dict,
    report_meta: dict,
    is_owner: bool,
) -> bytes:
    """
    Builds a professionally styled, print-ready Microsoft Excel (.xlsx) workbook:
    - BM's Laundry Shop official WashWise teal letterhead & report metadata
    - Frozen header row, AutoFilter, zebra rows, crisp borders & auto-fit widths
    - Strict Text ('@') cells for phone numbers & GCash refs (prevents mangling)
    - Genuine Peso currency cells ('₱#,##0.00') + live =SUM(...) Grand Total row
    - Landscape fit-to-1-page-wide print setup & signatory lines
    """
    wb = Workbook()
    ws = wb.active

    sheet_titles = {
        "sales": "Sales Report",
        "orders": "Order Logs",
        "sms": "SMS Logs",
        "audit": "Security Audit Trail",
    }
    ws.title = sheet_titles.get(active_tab, "WashWise Report")
    ws.views.sheetView[0].showGridLines = True

    # Tab column definitions: (header, col_kind, min_width, max_width)
    # col_kind: 'text_exact' (@), 'text', 'center', 'wrap', 'currency'
    if active_tab == "sales":
        columns = [
            ("Receipt ID", "text_exact", 13, 18),
            ("Order Number", "text_exact", 22, 26),
            ("Customer", "text", 20, 32),
            ("Method", "center", 12, 14),
            ("Reference No.", "text_exact", 18, 28),
            ("Amount Paid (PHP)", "currency", 18, 22),
            ("Cashier", "text", 18, 28),
            ("Date Paid (PHT)", "text_exact", 21, 24),
        ]
        table_records = [
            [
                r["receipt_code"],
                r["order_number"],
                r["customer_name"],
                r["method_clean"].upper(),
                r.get("transaction_reference") or "N/A",
                float(r["amount_dec"]),
                r["cashier_name"],
                r["paid_at_str"],
            ]
            for r in rows
        ]
    elif active_tab == "orders":
        columns = [
            ("Order Number", "text_exact", 22, 26),
            ("Customer", "text", 20, 30),
            ("Services", "wrap", 26, 44),
            ("Total Amount (PHP)", "currency", 19, 22),
            ("Payment Status", "center", 15, 18),
            ("Order Status", "center", 15, 18),
            ("Assigned Staff", "text", 18, 26),
            ("Date Created (PHT)", "text_exact", 21, 24),
        ]
        table_records = [
            [
                r["order_number"],
                r["customer_name"],
                r["services_summary"],
                float(r["amount_dec"]),
                "PAID" if r["is_paid_bool"] else "UNPAID",
                r["status_clean"].upper(),
                r["staff_name"],
                r["created_at_str"],
            ]
            for r in rows
        ]
    elif active_tab == "sms":
        columns = [
            ("Log ID", "text_exact", 12, 16),
            ("Source", "center", 12, 15),
            ("Recipient", "text", 18, 28),
            ("Phone Number", "text_exact", 16, 20),
            ("Order Number", "text_exact", 21, 26),
            ("Type", "text", 16, 22),
            ("Message", "wrap", 34, 52),
            ("Status", "center", 12, 15),
            ("Sent By", "text", 18, 24),
            ("Date Sent (PHT)", "text_exact", 21, 24),
        ]
        table_records = [
            [
                r["log_ref"],
                r["source"],
                r["recipient_name"],
                r["phone_number"],
                r["order_number"],
                r["message_type"],
                r["message_body"] or "—",
                r["status_raw"],
                r["sent_by"],
                r["created_at_str"],
            ]
            for r in rows
        ]
    else:
        columns = [
            ("Audit ID", "text_exact", 12, 16),
            ("Timestamp (PHT)", "text_exact", 21, 24),
            ("Actor", "text", 18, 26),
            ("Role", "center", 11, 14),
            ("Module", "center", 14, 18),
            ("Action", "text", 22, 32),
            ("Status", "center", 12, 15),
            ("Details", "wrap", 36, 56),
            ("IP Address", "text_exact", 15, 20),
        ]
        table_records = [
            [
                r["audit_code"],
                r["created_at_str"],
                r["actor_name"],
                r["actor_role"],
                r["entity_label"],
                r["action"],
                r["status_label"],
                r["details_text"],
                r["ip_display"],
            ]
            for r in rows
        ]

    num_cols = len(columns)
    last_col_letter = get_column_letter(num_cols)

    # WashWise Executive Palette & Reusable Styles
    font_family = "Calibri"
    title_fill = PatternFill("solid", fgColor="0F3D38")
    subtitle_fill = PatternFill("solid", fgColor="E6F4F1")
    meta_fill = PatternFill("solid", fgColor="F8FAFC")
    header_fill = PatternFill("solid", fgColor="1B6B61")
    zebra_fill = PatternFill("solid", fgColor="F4FAF9")
    white_fill = PatternFill("solid", fgColor="FFFFFF")
    total_fill = PatternFill("solid", fgColor="E6F4F1")

    thin_border_side = Side(style="thin", color="CBD5E1")
    header_bottom_side = Side(style="medium", color="0F3D38")
    total_top_side = Side(style="medium", color="1B6B61")
    sig_line_side = Side(style="thin", color="334155")

    cell_border = Border(
        left=thin_border_side,
        right=thin_border_side,
        top=thin_border_side,
        bottom=thin_border_side,
    )
    header_border = Border(
        left=thin_border_side,
        right=thin_border_side,
        top=thin_border_side,
        bottom=header_bottom_side,
    )
    total_border = Border(
        left=thin_border_side,
        right=thin_border_side,
        top=total_top_side,
        bottom=header_bottom_side,
    )

    # 1. Official BM's Laundry Shop Letterhead Banner (Rows 1–2)
    ws.merge_cells(f"A1:{last_col_letter}1")
    title_cell = ws["A1"]
    title_cell.value = f"BM'S LAUNDRY SHOP — {report_meta['title'].upper()}"
    title_cell.font = Font(name=font_family, size=14, bold=True, color="FFFFFF")
    title_cell.fill = title_fill
    title_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    ws.merge_cells(f"A2:{last_col_letter}2")
    sub_cell = ws["A2"]
    sub_cell.value = (
        "WashWise Integrated Laundry Management System  •  Official Counter & Accounting Report"
    )
    sub_cell.font = Font(name=font_family, size=10, italic=True, color="0F3D38")
    sub_cell.fill = subtitle_fill
    sub_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 20

    # 2. Metadata Summary Strip (Rows 3–4)
    mid_split = max(3, num_cols // 2)
    mid_left_letter = get_column_letter(mid_split)
    mid_right_start = get_column_letter(mid_split + 1)

    meta_rows = [
        (
            3,
            f"Scope: {report_meta['scope_label']}   |   Date Range: {report_meta['date_range_label']}",
            f"Active Filter: {report_meta['filter_label']}   |   Records: {len(rows)}",
        ),
        (
            4,
            f"Prepared By: {report_meta['prepared_by']} ({report_meta['prepared_role']})",
            f"Generated On: {report_meta['generated_at_pht']}",
        ),
    ]
    for row_idx, left_text, right_text in meta_rows:
        ws.merge_cells(f"A{row_idx}:{mid_left_letter}{row_idx}")
        ws.merge_cells(f"{mid_right_start}{row_idx}:{last_col_letter}{row_idx}")

        left_c = ws[f"A{row_idx}"]
        left_c.value = left_text
        left_c.font = Font(name=font_family, size=10, bold=True, color="1E293B")
        left_c.alignment = Alignment(horizontal="left", vertical="center", indent=1)

        right_c = ws[f"{mid_right_start}{row_idx}"]
        right_c.value = right_text
        right_c.font = Font(name=font_family, size=10, bold=False, color="334155")
        right_c.alignment = Alignment(horizontal="right", vertical="center", indent=1)

        for col_idx in range(1, num_cols + 1):
            mc = ws.cell(row=row_idx, column=col_idx)
            mc.fill = meta_fill
            mc.border = cell_border
        ws.row_dimensions[row_idx].height = 20

    # Blank visual spacer row (Row 5)
    ws.row_dimensions[5].height = 8

    # 3. Table Column Headers (Row 6)
    header_row_idx = 6
    ws.row_dimensions[header_row_idx].height = 26
    for col_idx, (col_title, col_kind, _min_w, _max_w) in enumerate(columns, start=1):
        cell = ws.cell(row=header_row_idx, column=col_idx, value=col_title)
        cell.font = Font(name=font_family, size=10.5, bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.border = header_border
        h_align = (
            "right"
            if col_kind == "currency"
            else "center"
            if col_kind == "center"
            else "left"
        )
        cell.alignment = Alignment(horizontal=h_align, vertical="center", wrap_text=True)

    # 4. Populate Data Rows (Row 7+)
    data_start_row = header_row_idx + 1
    current_row = data_start_row

    if table_records:
        for idx, record in enumerate(table_records):
            row_fill = zebra_fill if idx % 2 == 1 else white_fill
            has_long_wrap = False

            for col_idx, raw_val in enumerate(record, start=1):
                col_kind = columns[col_idx - 1][1]
                cell = ws.cell(row=current_row, column=col_idx)

                if col_kind == "currency":
                    cell.value = round(float(raw_val or 0.0), 2)
                    cell.number_format = "₱#,##0.00"
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                    cell.font = Font(name=font_family, size=10, bold=True, color="0F172A")
                elif col_kind == "text_exact":
                    # Explicit Text format '@' prevents Excel from stripping leading 0s or creating 1E+12
                    cell.value = _sanitize_excel_text(raw_val)
                    cell.number_format = "@"
                    cell.alignment = Alignment(horizontal="left", vertical="center")
                    cell.font = Font(name=font_family, size=10, color="1E293B")
                elif col_kind == "center":
                    cell.value = _sanitize_excel_text(raw_val)
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                    cell.font = Font(name=font_family, size=10, bold=True, color="0F3D38")
                elif col_kind == "wrap":
                    clean_txt = _sanitize_excel_text(raw_val)
                    cell.value = clean_txt
                    cell.alignment = Alignment(
                        horizontal="left", vertical="center", wrap_text=True
                    )
                    cell.font = Font(name=font_family, size=10, color="1E293B")
                    if len(clean_txt) > 55:
                        has_long_wrap = True
                else:
                    cell.value = _sanitize_excel_text(raw_val)
                    cell.alignment = Alignment(horizontal="left", vertical="center")
                    cell.font = Font(name=font_family, size=10, color="1E293B")

                cell.fill = row_fill
                cell.border = cell_border

            ws.row_dimensions[current_row].height = 30 if has_long_wrap else 21
            current_row += 1
    else:
        ws.merge_cells(f"A{current_row}:{last_col_letter}{current_row}")
        empty_cell = ws[f"A{current_row}"]
        empty_cell.value = "No records found for the selected filters."
        empty_cell.font = Font(name=font_family, size=10, italic=True, color="64748B")
        empty_cell.alignment = Alignment(horizontal="center", vertical="center")
        for col_idx in range(1, num_cols + 1):
            ec = ws.cell(row=current_row, column=col_idx)
            ec.fill = white_fill
            ec.border = cell_border
        ws.row_dimensions[current_row].height = 26
        current_row += 1

    data_end_row = current_row - 1

    # Enable Excel AutoFilter across the header & data rows
    ws.auto_filter.ref = f"A{header_row_idx}:{last_col_letter}{data_end_row}"

    # Freeze top banner + table headers so headers remain pinned while scrolling
    ws.freeze_panes = f"A{data_start_row}"

    # 5. Live =SUM(...) Grand Total Footer Row (Sales & Orders Tabs)
    if active_tab == "sales" and table_records:
        total_row = current_row
        ws.merge_cells(f"A{total_row}:E{total_row}")
        ws.merge_cells(f"G{total_row}:H{total_row}")

        lbl_cell = ws[f"A{total_row}"]
        lbl_cell.value = f"TOTAL PAID COLLECTIONS ({summary.get('tx_count', len(rows))} transactions)"
        lbl_cell.font = Font(name=font_family, size=10.5, bold=True, color="0F3D38")
        lbl_cell.alignment = Alignment(horizontal="right", vertical="center")

        sum_cell = ws[f"F{total_row}"]
        sum_cell.value = f"=SUM(F{data_start_row}:F{data_end_row})"
        sum_cell.number_format = "₱#,##0.00"
        sum_cell.font = Font(name=font_family, size=11, bold=True, color="0F3D38")
        sum_cell.alignment = Alignment(horizontal="right", vertical="center")

        cash_val = float(summary.get("cash_total", 0))
        gcash_val = float(summary.get("gcash_total", 0))
        note_cell = ws[f"G{total_row}"]
        note_cell.value = f"Cash: ₱{cash_val:,.2f}  •  GCash: ₱{gcash_val:,.2f}"
        note_cell.font = Font(name=font_family, size=9.5, bold=True, color="334155")
        note_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)

        for col_idx in range(1, num_cols + 1):
            tc = ws.cell(row=total_row, column=col_idx)
            tc.fill = total_fill
            tc.border = total_border
        ws.row_dimensions[total_row].height = 25
        current_row += 1

    elif active_tab == "orders" and table_records:
        total_row = current_row
        ws.merge_cells(f"A{total_row}:C{total_row}")
        ws.merge_cells(f"E{total_row}:H{total_row}")

        lbl_cell = ws[f"A{total_row}"]
        lbl_cell.value = f"TOTAL MATCHED ORDERS ({summary.get('total_orders', len(rows))} tickets)"
        lbl_cell.font = Font(name=font_family, size=10.5, bold=True, color="0F3D38")
        lbl_cell.alignment = Alignment(horizontal="right", vertical="center")

        sum_cell = ws[f"D{total_row}"]
        sum_cell.value = f"=SUM(D{data_start_row}:D{data_end_row})"
        sum_cell.number_format = "₱#,##0.00"
        sum_cell.font = Font(name=font_family, size=11, bold=True, color="0F3D38")
        sum_cell.alignment = Alignment(horizontal="right", vertical="center")

        note_cell = ws[f"E{total_row}"]
        note_cell.value = (
            f"Active: {summary.get('active_orders', 0)}  •  "
            f"Completed: {summary.get('completed_orders', 0)}  •  "
            f"Cancelled/Void: {summary.get('cancelled_orders', 0)}"
        )
        note_cell.font = Font(name=font_family, size=9.5, bold=True, color="334155")
        note_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)

        for col_idx in range(1, num_cols + 1):
            tc = ws.cell(row=total_row, column=col_idx)
            tc.fill = total_fill
            tc.border = total_border
        ws.row_dimensions[total_row].height = 25
        current_row += 1

    # 6. Official Signatory Block (For Direct Excel Printing & Remittance)
    sig_start = current_row + 2
    left_sig_end = get_column_letter(min(3, num_cols))
    right_sig_start = get_column_letter(max(num_cols - 2, 4))

    ws.merge_cells(f"A{sig_start}:{left_sig_end}{sig_start}")
    ws[f"A{sig_start}"].value = (
        "PREPARED BY:" if is_owner else "PREPARED & REMITTED BY:"
    )
    ws[f"A{sig_start}"].font = Font(name=font_family, size=9.5, bold=True, color="475569")

    ws.merge_cells(f"{right_sig_start}{sig_start}:{last_col_letter}{sig_start}")
    ws[f"{right_sig_start}{sig_start}"].value = (
        "REVIEWED / NOTED BY:" if is_owner else "VERIFIED & RECEIVED BY:"
    )
    ws[f"{right_sig_start}{sig_start}"].font = Font(
        name=font_family, size=9.5, bold=True, color="475569"
    )

    sig_line_row = sig_start + 2
    for col_idx in range(1, min(3, num_cols) + 1):
        ws.cell(row=sig_line_row, column=col_idx).border = Border(bottom=sig_line_side)
    for col_idx in range(max(num_cols - 2, 4), num_cols + 1):
        ws.cell(row=sig_line_row, column=col_idx).border = Border(bottom=sig_line_side)

    sig_name_row = sig_line_row + 1
    ws.merge_cells(f"A{sig_name_row}:{left_sig_end}{sig_name_row}")
    ws[f"A{sig_name_row}"].value = (
        f"{report_meta['prepared_by']} ({report_meta['prepared_role']})"
    )
    ws[f"A{sig_name_row}"].font = Font(name=font_family, size=10, bold=True, color="0F172A")

    ws.merge_cells(f"{right_sig_start}{sig_name_row}:{last_col_letter}{sig_name_row}")
    ws[f"{right_sig_start}{sig_name_row}"].value = (
        "Authorized Signatory" if is_owner else "Shop Owner / Manager"
    )
    ws[f"{right_sig_start}{sig_name_row}"].font = Font(
        name=font_family, size=10, bold=True, color="0F172A"
    )

    # 7. Auto-Fit Column Widths (Prevents '#####' Truncation in Microsoft Excel)
    for col_idx, (col_title, col_kind, min_w, max_w) in enumerate(columns, start=1):
        longest = len(col_title) + 3
        for record in table_records[:500]:
            val = record[col_idx - 1]
            if col_kind == "currency":
                val_len = len(f"₱{float(val or 0):,.2f}") + 3
            else:
                val_len = len(str(val or "")) + 3
            if val_len > longest:
                longest = val_len

        fitted_width = max(min_w, min(longest, max_w))
        ws.column_dimensions[get_column_letter(col_idx)].width = fitted_width

    # 8. Landscape Print Setup (1-Page Wide + Repeating Header Rows)
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = f"1:{header_row_idx}"

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()


def _build_csv_bytes(active_tab: str, rows: list[dict]) -> bytes:
    """Builds a UTF-8 BOM CSV with CWE-1236 formula injection protection."""
    output = io.StringIO()
    # UTF-8 BOM ensures Microsoft Excel on Windows displays Peso symbols cleanly
    output.write("\ufeff")
    writer = csv.writer(output)

    if active_tab == "sales":
        writer.writerow(
            [
                "Receipt ID",
                "Order Number",
                "Customer",
                "Method",
                "Reference No.",
                "Amount Paid (PHP)",
                "Cashier",
                "Date Paid (PHT)",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    _sanitize_csv_cell(r["receipt_code"]),
                    _sanitize_csv_cell(r["order_number"]),
                    _sanitize_csv_cell(r["customer_name"]),
                    _sanitize_csv_cell(r["method_clean"].upper()),
                    _sanitize_csv_cell(r.get("transaction_reference") or "N/A"),
                    f"{r['amount_dec']:.2f}",
                    _sanitize_csv_cell(r["cashier_name"]),
                    _sanitize_csv_cell(r["paid_at_str"]),
                ]
            )
    elif active_tab == "orders":
        writer.writerow(
            [
                "Order Number",
                "Customer",
                "Services",
                "Total Amount (PHP)",
                "Payment Status",
                "Order Status",
                "Assigned Staff",
                "Date Created (PHT)",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    _sanitize_csv_cell(r["order_number"]),
                    _sanitize_csv_cell(r["customer_name"]),
                    _sanitize_csv_cell(r["services_summary"]),
                    f"{r['amount_dec']:.2f}",
                    "PAID" if r["is_paid_bool"] else "UNPAID",
                    _sanitize_csv_cell(r["status_clean"].upper()),
                    _sanitize_csv_cell(r["staff_name"]),
                    _sanitize_csv_cell(r["created_at_str"]),
                ]
            )
    elif active_tab == "sms":
        writer.writerow(
            [
                "Log ID",
                "Source",
                "Recipient",
                "Phone Number",
                "Order Number",
                "Type",
                "Message",
                "Status",
                "Sent By",
                "Date Sent (PHT)",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    _sanitize_csv_cell(r["log_ref"]),
                    _sanitize_csv_cell(r["source"]),
                    _sanitize_csv_cell(r["recipient_name"]),
                    _sanitize_csv_cell(r["phone_number"]),
                    _sanitize_csv_cell(r["order_number"]),
                    _sanitize_csv_cell(r["message_type"]),
                    _sanitize_csv_cell(r["message_body"]),
                    _sanitize_csv_cell(r["status_raw"]),
                    _sanitize_csv_cell(r["sent_by"]),
                    _sanitize_csv_cell(r["created_at_str"]),
                ]
            )
    else:
        writer.writerow(
            [
                "Audit ID",
                "Timestamp (PHT)",
                "Actor",
                "Role",
                "Module",
                "Action",
                "Status",
                "Details",
                "IP Address",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    _sanitize_csv_cell(r["audit_code"]),
                    _sanitize_csv_cell(r["created_at_str"]),
                    _sanitize_csv_cell(r["actor_name"]),
                    _sanitize_csv_cell(r["actor_role"]),
                    _sanitize_csv_cell(r["entity_label"]),
                    _sanitize_csv_cell(r["action"]),
                    _sanitize_csv_cell(r["status_label"]),
                    _sanitize_csv_cell(r["details_text"]),
                    _sanitize_csv_cell(r["ip_display"]),
                ]
            )

    return output.getvalue().encode("utf-8")


@bp.route("/reports")
@login_required
def reports():
    """
    Renders the role-scoped Reports view:
    - Owner: Full 4-tab hub (Sales, Orders, SMS, Security Audit Trail) across the entire shop.
    - Staff: Strict personal Sales Report view (payments received by the signed-in Staff)
             with Print/PDF, auto-formatted Excel (.xlsx), and CSV export.
    """
    role = session.get("role", "Staff")
    user_id = session.get("user_id")
    is_owner = role == "Owner"
    actor_name = _get_actor_display_name()

    # Block direct URL tampering by Staff trying to open Owner-only report tabs
    requested_tab = (request.args.get("tab") or "sales").strip().lower()
    if not is_owner and requested_tab not in ("", "sales"):
        _log_audit(
            action="Report Access Denied",
            status="failed",
            details=(
                f"Staff '{actor_name}' attempted to access restricted "
                f"'{requested_tab}' report tab."
            ),
        )
        flash(
            "Staff accounts can only view and export their own Sales Report.",
            "error",
        )
        return redirect(url_for("reports.reports", tab="sales"))

    filters = _parse_report_filters(is_owner=is_owner)
    active_tab = filters["tab"]

    rows: list[dict] = []
    summary: dict = {}

    if active_tab == "sales":
        rows, summary = _fetch_sales_report(
            filters,
            staff_user_id=None if is_owner else user_id,
            row_limit=REPORT_ROW_LIMIT,
        )
    elif active_tab == "orders":
        rows, summary = _fetch_order_logs(filters, row_limit=REPORT_ROW_LIMIT)
    elif active_tab == "sms":
        rows, summary = _fetch_sms_logs(filters, row_limit=REPORT_ROW_LIMIT)
    else:
        rows, summary = _fetch_audit_logs(filters, row_limit=REPORT_ROW_LIMIT)

    report_meta = _build_report_metadata(active_tab, filters, is_owner, actor_name)

    return render_template(
        "dashboard/reports.html",
        active_tab=active_tab,
        is_owner=is_owner,
        filters=filters,
        rows=rows,
        summary=summary,
        report_meta=report_meta,
    )


@bp.route("/reports/export")
@login_required
def export_report():
    """
    Streams either an auto-formatted Microsoft Excel (.xlsx) workbook (default)
    or a UTF-8 BOM CSV (?format=csv) matching the user's authorized report tab
    and filters. Staff exports are strictly locked to personal sales.
    """
    role = session.get("role", "Staff")
    user_id = session.get("user_id")
    is_owner = role == "Owner"
    actor_name = _get_actor_display_name()

    requested_tab = (request.args.get("tab") or "sales").strip().lower()
    if not is_owner and requested_tab not in ("", "sales"):
        _log_audit(
            action="Report Export Denied",
            status="failed",
            details=(
                f"Staff '{actor_name}' attempted to export restricted "
                f"'{requested_tab}' report tab."
            ),
        )
        flash("You only have permission to export your own Sales Report.", "error")
        return redirect(url_for("reports.reports", tab="sales"))

    export_fmt = (request.args.get("format") or "xlsx").strip().lower()
    if export_fmt not in ALLOWED_EXPORT_FORMATS:
        export_fmt = "xlsx"

    filters = _parse_report_filters(is_owner=is_owner)
    active_tab = filters["tab"]

    if active_tab == "sales":
        rows, summary = _fetch_sales_report(
            filters,
            staff_user_id=None if is_owner else user_id,
            row_limit=EXPORT_ROW_LIMIT,
        )
    elif active_tab == "orders":
        rows, summary = _fetch_order_logs(filters, row_limit=EXPORT_ROW_LIMIT)
    elif active_tab == "sms":
        rows, summary = _fetch_sms_logs(filters, row_limit=EXPORT_ROW_LIMIT)
    else:
        rows, summary = _fetch_audit_logs(filters, row_limit=EXPORT_ROW_LIMIT)

    report_meta = _build_report_metadata(active_tab, filters, is_owner, actor_name)

    stamp = datetime.now(PHT).strftime("%Y%m%d_%H%M%S")
    scope_prefix = "" if is_owner else "staff_"
    filename = f"washwise_{scope_prefix}{active_tab}_report_{stamp}.{export_fmt}"

    date_range_note = ""
    if filters["start_date"] or filters["end_date"]:
        start_lbl = filters["start_date"] or "Beginning"
        end_lbl = filters["end_date"] or "Present"
        date_range_note = f", {start_lbl} to {end_lbl}"

    scope_note = "Shop-Wide" if is_owner else f"Staff Personal ({actor_name})"
    _log_audit(
        action="Report Exported",
        details=(
            f"Exported {scope_note} {active_tab.upper()} {export_fmt.upper()} "
            f"({len(rows)} rows{date_range_note})."
        ),
    )

    if export_fmt == "xlsx":
        xlsx_bytes = _build_excel_workbook(
            active_tab=active_tab,
            rows=rows,
            summary=summary,
            report_meta=report_meta,
            is_owner=is_owner,
        )
        response = Response(
            xlsx_bytes,
            mimetype=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
        )
    else:
        csv_bytes = _build_csv_bytes(active_tab=active_tab, rows=rows)
        response = Response(csv_bytes, mimetype="text/csv; charset=utf-8")

    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    return response