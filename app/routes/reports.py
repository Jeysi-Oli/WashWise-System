"""
==============================================================================
MODULE: app/routes/reports.py
DESCRIPTION: Dedicated Owner Reports & Logs Blueprint.
             Provides a 4-tab audit and operational reporting hub:
               1. Sales Report (exact Decimal totals, Cash vs. GCash breakdown)
               2. Order Logs (lifecycle tracking, itemized services, payment tag)
               3. Unified SMS Logs (merges sms_logs + sms_notifications)
               4. Security Audit Trail (parsed audit_log events & actors)
             Includes date-range/category filtering, Excel-safe UTF-8 BOM CSV
             exports with CSV formula-injection neutralization, and audit logging.
==============================================================================
"""

import csv
import io
import json
import logging
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from flask import (
    Blueprint,
    Response,
    render_template,
    request,
    session,
)

from app.db import get_db_cursor
from app.utils import login_required, role_required

logger = logging.getLogger(__name__)

bp = Blueprint("reports", __name__)

VALID_TABS = ("sales", "orders", "sms", "audit")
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
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _get_client_ip() -> str:
    """Returns the client IP address for security audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


def _log_audit(
    action: str,
    status: str = "success",
    details: str = "",
    entity_id=None,
) -> None:
    """Records report export activity in the audit_log table."""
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


def _parse_report_filters() -> dict:
    """
    Extracts and normalizes active tab, date range, and tab-specific filters
    from request.args. Automatically swaps dates if start_date > end_date.
    """
    tab = (request.args.get("tab") or "sales").strip().lower()
    if tab not in VALID_TABS:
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


def _sanitize_csv_cell(value) -> str:
    """
    Neutralizes spreadsheet formula injection (CWE-1236) by prefixing cells
    starting with formula triggers (=, +, -, @, tab, CR) with a single quote.
    """
    text = "" if value is None else str(value)
    if text and text[0] in CSV_FORMULA_PREFIXES:
        return f"'{text}"
    return text


def _normalize_sms_status(raw_status: str) -> str:
    """Maps raw Semaphore / local SMS status strings into 'sent' or 'failed'."""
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
    """Formats a datetime value consistently for tables and CSV exports."""
    if isinstance(dt_val, datetime):
        return dt_val.strftime("%Y-%m-%d %I:%M %p")
    return str(dt_val) if dt_val else "N/A"


def _fetch_sales_report(filters: dict) -> tuple[list[dict], dict]:
    """Queries paid sales records and computes exact Decimal revenue KPIs."""
    where_clauses = ["p.payment_status = 'paid'"]
    params: list = []

    if filters["start_date"]:
        where_clauses.append("DATE(p.paid_at) >= %s")
        params.append(filters["start_date"])
    if filters["end_date"]:
        where_clauses.append("DATE(p.paid_at) <= %s")
        params.append(filters["end_date"])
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
            tuple(params + [REPORT_ROW_LIMIT]),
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


def _fetch_order_logs(filters: dict) -> tuple[list[dict], dict]:
    """Queries full order lifecycle records with itemized service summaries."""
    where_clauses = ["1 = 1"]
    params: list = []

    if filters["start_date"]:
        where_clauses.append("DATE(o.created_at) >= %s")
        params.append(filters["start_date"])
    if filters["end_date"]:
        where_clauses.append("DATE(o.created_at) <= %s")
        params.append(filters["end_date"])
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
            tuple(params + [REPORT_ROW_LIMIT]),
        )
        rows = cursor.fetchall()

    active_cnt = 0
    completed_cnt = 0
    cancelled_cnt = 0

    for row in rows:
        status_clean = (row.get("status") or "pending").strip().lower()
        if status_clean in ("pending", "in process", "ready"):
            active_cnt += 1
        elif status_clean == "completed":
            completed_cnt += 1
        elif status_clean in ("cancelled", "voided"):
            cancelled_cnt += 1

        row["status_clean"] = status_clean
        row["status_slug"] = status_clean.replace(" ", "-")
        row["customer_name"] = f"{row['first_name']} {row['last_name']}".strip()
        row["staff_name"] = (
            f"{row.get('staff_fname') or 'Staff'} {row.get('staff_lname') or ''}"
        ).strip()
        row["services_summary"] = row.get("services_summary") or "Laundry Service"
        row["amount_dec"] = Decimal(str(row.get("total_amount") or 0)).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        row["is_paid_bool"] = bool(row.get("is_paid"))
        row["created_at_str"] = _format_dt(row.get("created_at"))

    summary = {
        "total_orders": len(rows),
        "active_orders": active_cnt,
        "completed_orders": completed_cnt,
        "cancelled_orders": cancelled_cnt,
    }
    return rows, summary


def _fetch_sms_logs(filters: dict) -> tuple[list[dict], dict]:
    """
    Merges manual/templated messages (sms_logs) and automated Semaphore pickup
    alerts (sms_notifications) into a single chronological SMS report.
    """
    merged: list[dict] = []

    date_clauses: list[str] = []
    date_params: list = []
    if filters["start_date"]:
        date_clauses.append("DATE(src.created_at) >= %s")
        date_params.append(filters["start_date"])
    if filters["end_date"]:
        date_clauses.append("DATE(src.created_at) <= %s")
        date_params.append(filters["end_date"])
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
                tuple(date_params + [REPORT_ROW_LIMIT]),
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
                        "message_type": (row.get("message_type") or "custom").replace("_", " ").title(),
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
                    src.semaphore_status,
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
                tuple(date_params + [REPORT_ROW_LIMIT]),
            )
            for row in cursor.fetchall():
                cust_name = (
                    f"{row.get('first_name') or ''} {row.get('last_name') or ''}"
                ).strip() or "Customer"
                norm_status = _normalize_sms_status(row.get("semaphore_status"))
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
                        "status_raw": (row.get("semaphore_status") or norm_status).upper(),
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
    merged = merged[:REPORT_ROW_LIMIT]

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


def _fetch_audit_logs(filters: dict) -> tuple[list[dict], dict]:
    """Queries the security audit_log table and parses structured event details."""
    where_clauses = ["1 = 1"]
    params: list = []

    if filters["start_date"]:
        where_clauses.append("DATE(a.created_at) >= %s")
        params.append(filters["start_date"])
    if filters["end_date"]:
        where_clauses.append("DATE(a.created_at) <= %s")
        params.append(filters["end_date"])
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
            tuple(params + [REPORT_ROW_LIMIT]),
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


@bp.route("/reports")
@login_required
@role_required("Owner")
def reports():
    """Renders the Owner Reports & Logs 4-tab hub with live filters and summary KPIs."""
    filters = _parse_report_filters()
    active_tab = filters["tab"]

    rows: list[dict] = []
    summary: dict = {}

    if active_tab == "sales":
        rows, summary = _fetch_sales_report(filters)
    elif active_tab == "orders":
        rows, summary = _fetch_order_logs(filters)
    elif active_tab == "sms":
        rows, summary = _fetch_sms_logs(filters)
    else:
        rows, summary = _fetch_audit_logs(filters)

    return render_template(
        "dashboard/reports.html",
        active_tab=active_tab,
        filters=filters,
        rows=rows,
        summary=summary,
    )


@bp.route("/reports/export")
@login_required
@role_required("Owner")
def export_report():
    """
    Streams an Excel-compatible UTF-8 BOM CSV export matching the Owner's
    active report tab and filters, with formula-injection protection and
    security audit logging.
    """
    filters = _parse_report_filters()
    active_tab = filters["tab"]

    output = io.StringIO()
    # UTF-8 BOM ensures Microsoft Excel on Windows displays Peso symbols cleanly
    output.write("\ufeff")
    writer = csv.writer(output)

    if active_tab == "sales":
        rows, _ = _fetch_sales_report(filters)
        writer.writerow(
            [
                "Receipt ID",
                "Order Number",
                "Customer",
                "Method",
                "Reference No.",
                "Amount Paid (PHP)",
                "Cashier",
                "Date Paid",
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
        rows, _ = _fetch_order_logs(filters)
        writer.writerow(
            [
                "Order Number",
                "Customer",
                "Services",
                "Total Amount (PHP)",
                "Payment Status",
                "Order Status",
                "Assigned Staff",
                "Date Created",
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
        rows, _ = _fetch_sms_logs(filters)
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
                "Date Sent",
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
        rows, _ = _fetch_audit_logs(filters)
        writer.writerow(
            [
                "Audit ID",
                "Timestamp",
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

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"washwise_{active_tab}_report_{stamp}.csv"

    date_range_note = ""
    if filters["start_date"] or filters["end_date"]:
        start_lbl = filters["start_date"] or "Beginning"
        end_lbl = filters["end_date"] or "Present"
        date_range_note = f", {start_lbl} to {end_lbl}"

    _log_audit(
        action="Report Exported",
        details=f"Exported {active_tab.upper()} CSV ({len(rows)} rows{date_range_note}).",
    )

    csv_bytes = output.getvalue().encode("utf-8")
    response = Response(csv_bytes, mimetype="text/csv; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response