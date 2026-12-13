import json
import os
from datetime import date as dt_date
from datetime import time as dt_time
from uuid import UUID, uuid4
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest, urlopen

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from psycopg import errors

from app.infrastructure.db.connection import get_connection
from app.interfaces.http.orders_router import (
    _apply_block_cooldown,
    _fetch_accessible_warehouse_ids,
    _fetch_keycloak_user,
    _get_problem_settings,
    _is_admin,
    _is_superadmin,
    _mark_block_cleared,
    _require_superadmin,
    _require_tenant_id,
    _require_user_uuid,
    _user_display_name_from_uuid,
    _user_lite_from_keycloak_payload,
)

router = APIRouter(prefix="/report", tags=["orders-report"])
BUSINESS_TIMEZONE = "Europe/Moscow"
FINANCE_BASE_URL = os.getenv("FINANCE_BASE_URL", "http://finance:8000").rstrip("/")
STAFF_BASE_URL = os.getenv("STAFF_BASE_URL", "http://staff:8000").rstrip("/")


class UserLiteOut(BaseModel):
    user_uuid: str
    username: str
    email: str
    full_name: str


class OrderReportIssueCreateIn(BaseModel):
    issue_kind: str = Field(min_length=1, max_length=50)
    reason: str = Field(min_length=1, max_length=4000)


class OrderReportIssueKindUpdateIn(BaseModel):
    issue_kind: str | None = Field(default=None, max_length=50)


class OrderReportCheckUpdateIn(BaseModel):
    checked: bool


class OrderReportIssueHistoryOut(BaseModel):
    id: UUID
    issue_kind: str
    reason: str
    created_by_uuid: str | None = None
    created_by_name: str = ""
    created_at: str


class OrderReportCommentCreateIn(BaseModel):
    comment: str = Field(min_length=1, max_length=4000)


class OrderReportCommentHistoryOut(BaseModel):
    id: UUID
    comment: str
    created_by_uuid: str | None = None
    created_by_name: str = ""
    created_at: str


class OrderReportLineIn(BaseModel):
    order_id: UUID
    order_number: int | None = None
    service_name: str = ""
    service_object_name: str = ""
    work_type_name: str = ""
    revenue: float = 0
    paid_revenue: float | None = None
    prepayment: float = 0
    salary_revenue: float | None = None
    salary_cost_price: float | None = None
    cost_price: float = 0
    comment: str = ""
    profit_percent: int = Field(default=0, ge=0, le=100)
    is_old_order: bool = False
    payment_ledger_entry_ids: list[UUID] = Field(default_factory=list)


class ConsumableItem(BaseModel):
    name: str = Field(default="", max_length=255)
    amount: float = Field(default=0, ge=0)


class OrderReportBuybackSaleIn(BaseModel):
    id: UUID
    profit_percent: int = Field(default=20, ge=0, le=100)


class OrderReportCreateIn(BaseModel):
    report_date: dt_date
    warehouse_id: UUID
    warehouse_name: str = Field(min_length=1, max_length=255)
    work_start_time: dt_time
    work_end_time: dt_time
    late_start_reason: str | None = Field(default=None, max_length=4000)
    early_end_reason: str | None = Field(default=None, max_length=4000)
    day_rows: list[OrderReportLineIn] = Field(default_factory=list)
    old_money_rows: list[OrderReportLineIn] = Field(default_factory=list)
    minimum_salary: float = Field(default=1000, ge=0)
    salary_cash_from_change: float = Field(default=0, ge=0)
    salary_cash_from_revenue: float = Field(default=0, ge=0)
    cash_amount: float = Field(default=0, ge=0)
    cashless_amount: float = Field(default=0, ge=0)
    consumables: list[ConsumableItem] = Field(default_factory=list)
    buyback_sales: list[OrderReportBuybackSaleIn] = Field(default_factory=list)


class OrderReportBuybackSaleOut(BaseModel):
    id: UUID
    deal_uuid: UUID
    deal_number: int | None = None
    deal_title: str = ""
    sale_amount: float = 0
    cost_amount: float = 0
    payment_method: str = "cashbox"
    sold_by_name: str = ""
    sold_at: str = ""


class OrderReportLineOut(BaseModel):
    id: UUID
    order_id: UUID
    order_number: int | None = None
    service_name: str = ""
    service_object_name: str = ""
    work_type_name: str = ""
    revenue: float = 0
    paid_revenue: float = 0
    prepayment: float = 0
    cost_price: float = 0
    comment: str = ""
    profit_percent: int = 0
    is_old_order: bool = False
    sort_order: int = 0

def _finance_request(path: str, payload: dict) -> dict:
    request = UrlRequest(
        f"{FINANCE_BASE_URL}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"content-type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            detail = str(json.loads(raw).get("detail") or raw)
        except Exception:
            detail = raw
        raise HTTPException(status_code=409, detail=detail or "finance rejected payment entries") from exc
    except URLError as exc:
        raise HTTPException(status_code=503, detail=f"finance unavailable: {exc.reason}") from exc


def _assign_report_payments(report_id: UUID, lines: list[OrderReportLineIn]) -> None:
    entries: list[dict[str, str]] = []
    expected_by_order: dict[UUID, float] = {}
    seen_entry_ids: set[UUID] = set()
    for line in lines:
        entry_ids = list(line.payment_ledger_entry_ids or [])
        paid_revenue = float(line.paid_revenue or 0)
        if entry_ids or abs(paid_revenue) > 0.005:
            expected_by_order[line.order_id] = expected_by_order.get(line.order_id, 0.0) + paid_revenue
        for entry_id in entry_ids:
            if entry_id in seen_entry_ids:
                raise HTTPException(status_code=400, detail="payment ledger entry is duplicated in report")
            seen_entry_ids.add(entry_id)
            entries.append({"ledger_entry_id": str(entry_id), "order_uuid": str(line.order_id)})
    _finance_request(
        "/finance/payment-ledger/assign-to-report",
        {
            "report_id": str(report_id),
            "entries": entries,
            "expected_totals": [
                {"order_uuid": str(order_id), "amount": amount}
                for order_id, amount in expected_by_order.items()
            ],
        },
    )


def _fetch_buyback_sales_for_report(warehouse_id: UUID, report_date: dt_date) -> dict[str, dict]:
    request = UrlRequest(
        f"{FINANCE_BASE_URL}/finance/buyback-sales?warehouse_id={warehouse_id}&unreported=true&sold_date={report_date.isoformat()}&limit=2000",
        method="GET",
    )
    try:
        with urlopen(request, timeout=10) as response:
            rows = json.loads(response.read().decode("utf-8") or "[]")
    except (HTTPError, URLError) as exc:
        raise HTTPException(status_code=503, detail=f"finance unavailable: {exc}") from exc
    return {str(row["id"]): row for row in rows}


def _buyback_sale_lines(
    sales: list[OrderReportBuybackSaleIn], sales_by_id: dict[str, dict]
) -> list[OrderReportLineIn]:
    lines: list[OrderReportLineIn] = []
    for item in sales:
        row = sales_by_id.get(str(item.id))
        if row is None:
            raise HTTPException(status_code=409, detail="Продажа скупки не найдена или уже учтена в отчёте")
        lines.append(
            OrderReportLineIn(
                order_id=UUID(str(row["deal_uuid"])),
                order_number=row.get("deal_number"),
                service_name="Скупка",
                service_object_name=str(row.get("deal_title") or ""),
                work_type_name="Продажа скупки",
                revenue=float(row.get("sale_amount") or 0),
                paid_revenue=float(row.get("sale_amount") or 0),
                cost_price=float(row.get("cost_amount") or 0),
                profit_percent=item.profit_percent,
            )
        )
    return lines


def _assign_report_buyback_sales(report_id: UUID, warehouse_id: UUID, sale_ids: list[UUID], expected_total: float) -> None:
    if not sale_ids and abs(float(expected_total or 0)) <= 0.005:
        return
    _finance_request(
        "/finance/buyback-sales/assign-to-report",
        {
            "report_id": str(report_id),
            "warehouse_id": str(warehouse_id),
            "sale_ids": [str(item) for item in sale_ids],
            "expected_total": float(expected_total or 0),
        },
    )


def _release_report_payments(report_id: UUID) -> None:
    _finance_request(f"/finance/payment-ledger/release-report/{report_id}", {})
    _finance_request(f"/finance/buyback-sales/release-report/{report_id}", {})


def _fetch_report_buyback_sales(report_id: UUID) -> list[OrderReportBuybackSaleOut]:
    request = UrlRequest(
        f"{FINANCE_BASE_URL}/finance/buyback-sales?report_id={report_id}&limit=500",
        method="GET",
    )
    try:
        with urlopen(request, timeout=10) as response:
            rows = json.loads(response.read().decode("utf-8") or "[]")
    except Exception:
        return []
    return [
        OrderReportBuybackSaleOut(
            id=row["id"],
            deal_uuid=row["deal_uuid"],
            deal_number=row.get("deal_number"),
            deal_title=str(row.get("deal_title") or ""),
            sale_amount=float(row.get("sale_amount") or 0),
            cost_amount=float(row.get("cost_amount") or 0),
            payment_method=str(row.get("payment_method") or "cashbox"),
            sold_by_name=str(row.get("sold_by_name") or ""),
            sold_at=str(row.get("sold_at") or ""),
        )
        for row in rows
    ]


def _ensure_staff_violations_answered(user_uuid: str) -> None:
    request = UrlRequest(
        f"{STAFF_BASE_URL}/staff/violations?user_uuid={user_uuid}&limit=1000",
        headers={"x-user-uuid": user_uuid},
        method="GET",
    )
    try:
        with urlopen(request, timeout=10) as response:
            violations = json.loads(response.read().decode("utf-8") or "[]") or []
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        raise HTTPException(status_code=409, detail=raw or "staff rejected violation check") from exc
    except URLError as exc:
        raise HTTPException(status_code=503, detail=f"staff unavailable: {exc.reason}") from exc
    unanswered = [
        item for item in violations
        if not any(str(c.get("user_uuid") or "").strip() == user_uuid for c in item.get("comments") or [])
    ]
    if unanswered:
        raise HTTPException(status_code=409, detail="Ответьте на все выданные нарушения перед созданием отчёта.")


class OrderReportMissingOrderOut(BaseModel):
    order_id: UUID
    order_number: int | None = None


class OrderReportSummaryOut(BaseModel):
    id: UUID
    report_number: int
    report_date: str
    warehouse_id: UUID
    warehouse_name: str = ""
    total_revenue: float = 0
    total_master_salary: float = 0
    total_cash_remainder: float = 0
    minimum_salary: float = 0
    salary_cash_from_change: float = 0
    salary_cash_from_revenue: float = 0
    cash_amount: float = 0
    cashless_amount: float = 0
    consumables: list[ConsumableItem] = Field(default_factory=list)
    checked_by_admin_uuid: str | None = None
    checked_at: str | None = None
    created_by_uuid: str | None = None
    created_by_name: str = ""
    issue_kind: str | None = None
    created_at: str
    work_start_time: str
    work_end_time: str
    late_start_reason: str | None = None
    early_end_reason: str | None = None


class OrderReportDetailOut(OrderReportSummaryOut):
    lines: list[OrderReportLineOut] = Field(default_factory=list)
    buyback_sales: list[OrderReportBuybackSaleOut] = Field(default_factory=list)
    day_orders_total_count: int = 0
    day_report_orders_count: int = 0
    missing_day_orders: list[OrderReportMissingOrderOut] = Field(default_factory=list)


class OrderReportListOut(BaseModel):
    items: list[OrderReportSummaryOut]
    total: int
    page: int
    page_size: int
    total_pages: int


class ReportSummaryOut(BaseModel):
    date_from: str
    date_to: str
    reports_count: int = 0
    reports_orders_count: int = 0
    reports_revenue: float = 0
    total_master_salary: float = 0
    total_cost_price: float = 0
    total_cash_remainder: float = 0
    all_orders_count: int = 0
    all_orders_revenue: float = 0


class OrderReportProblemReminderOut(BaseModel):
    report_id: UUID
    report_number: int
    report_date: str
    warehouse_id: UUID
    warehouse_name: str = ""
    created_by_uuid: str | None = None
    created_by_name: str = ""
    problem_since: str
    days_overdue: int = 0


def _report_totals(lines: list[OrderReportLineIn]) -> tuple[float, float, float]:
    revenue = 0.0
    master_salary = 0.0
    cash_remainder = 0.0
    for line in lines:
        line_paid_revenue = float(line.paid_revenue if line.paid_revenue is not None else line.revenue or 0)
        if abs(line_paid_revenue) <= 0.005 and abs(float(line.prepayment or 0)) <= 0.005:
            continue
        line_salary_revenue = float(line.salary_revenue if line.salary_revenue is not None else line.revenue or 0)
        line_salary_cost = float(line.salary_cost_price if line.salary_cost_price is not None else line.cost_price or 0)
        line_profit = line_salary_revenue - line_salary_cost
        line_master_salary = max(0.0, line_profit * (int(line.profit_percent or 0) / 100.0))
        revenue += line_paid_revenue
        master_salary += line_master_salary
        cash_remainder += line_paid_revenue - line_master_salary
    return revenue, master_salary, cash_remainder


def _validate_report_work_time(payload: OrderReportCreateIn) -> tuple[bool, str | None, bool, str | None]:
    start = payload.work_start_time
    end = payload.work_end_time
    for value in (start, end):
        if value.second or value.microsecond or value.minute % 10:
            raise HTTPException(status_code=400, detail="Рабочее время должно быть указано с шагом 10 минут.")
    if start < dt_time(10, 0) or end > dt_time(22, 0):
        raise HTTPException(status_code=400, detail="Рабочее время должно быть в диапазоне с 10:00 до 22:00.")
    if end <= start:
        raise HTTPException(status_code=400, detail="Время окончания работы должно быть позже времени начала.")
    is_late_start = start > dt_time(11, 0)
    late_start_reason = str(payload.late_start_reason or "").strip()
    if is_late_start and not late_start_reason:
        raise HTTPException(status_code=400, detail="Укажите причину начала работы позже 11:00.")
    is_early_end = end < dt_time(19, 50)
    early_end_reason = str(payload.early_end_reason or "").strip()
    if is_early_end and not early_end_reason:
        raise HTTPException(status_code=400, detail="Укажите причину окончания работы раньше 19:50.")
    return (
        is_late_start,
        late_start_reason if is_late_start else None,
        is_early_end,
        early_end_reason if is_early_end else None,
    )


def _parse_consumables(raw) -> list[ConsumableItem]:
    if not raw:
        return []
    items = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(items, list):
        return []
    result: list[ConsumableItem] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        amount = float(item.get("amount") or 0)
        if name or amount > 0:
            result.append(ConsumableItem(name=name, amount=amount))
    return result


def _report_summary_from_row(row) -> OrderReportSummaryOut:
    return OrderReportSummaryOut(
        id=row[0],
        report_number=int(row[1] or 0),
        report_date=row[2].isoformat(),
        warehouse_id=row[3],
        warehouse_name=str(row[4] or "").strip(),
        total_revenue=float(row[5] or 0),
        total_master_salary=float(row[6] or 0),
        total_cash_remainder=float(row[7] or 0),
        minimum_salary=float(row[8] or 0),
        salary_cash_from_change=float(row[9] or 0),
        salary_cash_from_revenue=float(row[10] or 0),
        cash_amount=float(row[21] or 0),
        cashless_amount=float(row[22] or 0),
        consumables=_parse_consumables(row[20] if len(row) > 20 else None),
        checked_by_admin_uuid=row[11],
        checked_at=row[12].isoformat() if row[12] else None,
        created_by_uuid=row[13],
        created_by_name=_user_display_name_from_uuid(row[13]),
        issue_kind=str(row[14] or "").strip() or None,
        created_at=row[15].isoformat(),
        work_start_time=row[16].strftime("%H:%M"),
        work_end_time=row[17].strftime("%H:%M"),
        late_start_reason=str(row[18] or "").strip() or None,
        early_end_reason=str(row[19] or "").strip() or None,
    )


def _ensure_report_access(cur, request: Request, report_id: UUID) -> None:
    tenant_id = _require_tenant_id(request)
    params: list = [report_id, tenant_id]
    where_parts = ["r.id = %s", "r.tenant_id = %s"]
    if not _is_superadmin(request):
        accessible_warehouse_ids = _fetch_accessible_warehouse_ids(request)
        if not accessible_warehouse_ids:
            raise HTTPException(status_code=404, detail="report not found or unavailable")
        where_parts.append("r.warehouse_id = ANY(%s::uuid[])")
        params.append(accessible_warehouse_ids)
    cur.execute(
        f"""
        SELECT 1
        FROM order_reports r
        WHERE {' AND '.join(where_parts)}
        LIMIT 1
        """,
        tuple(params),
    )
    if cur.fetchone() is None:
        raise HTTPException(status_code=404, detail="report not found or unavailable")


def _report_day_order_coverage(cur, tenant_id: str, report_date, warehouse_id, lines: list[OrderReportLineOut]):
    included_order_ids = {line.order_id for line in lines if not line.is_old_order}
    cur.execute(
        """
        SELECT id, order_number
        FROM orders
        WHERE warehouse_id = %s
          AND tenant_id = %s
          AND created_at >= (%s::date::timestamp AT TIME ZONE %s)
          AND created_at < ((%s::date::timestamp + INTERVAL '1 day') AT TIME ZONE %s)
        ORDER BY order_number ASC NULLS LAST, created_at ASC
        """,
        (warehouse_id, tenant_id, report_date, BUSINESS_TIMEZONE, report_date, BUSINESS_TIMEZONE),
    )
    day_orders = cur.fetchall()
    missing_orders = [
        OrderReportMissingOrderOut(order_id=row[0], order_number=row[1])
        for row in day_orders
        if row[0] not in included_order_ids
    ]
    return len(day_orders), len(included_order_ids), missing_orders


@router.post("/reports", response_model=OrderReportDetailOut, status_code=201)
def create_order_report(payload: OrderReportCreateIn, request: Request) -> OrderReportDetailOut:
    conn = None
    ledger_assigned = False
    report_id = uuid4()
    try:
        if not _is_superadmin(request):
            accessible_warehouse_ids = _fetch_accessible_warehouse_ids(request)
            if str(payload.warehouse_id) not in {str(x) for x in accessible_warehouse_ids}:
                raise HTTPException(status_code=403, detail="forbidden for selected warehouse")
        tenant_id = _require_tenant_id(request)
        created_by_uuid = _require_user_uuid(request)
        _ensure_staff_violations_answered(created_by_uuid)
        is_late_start, late_start_reason, is_early_end, early_end_reason = _validate_report_work_time(payload)
        sales_by_id = _fetch_buyback_sales_for_report(payload.warehouse_id, payload.report_date)
        buyback_lines = _buyback_sale_lines(list(payload.buyback_sales or []), sales_by_id)
        all_lines = list(payload.day_rows or []) + list(payload.old_money_rows or []) + buyback_lines
        total_revenue, total_master_salary, total_cash_remainder = _report_totals(all_lines)
        minimum_salary = float(payload.minimum_salary or 0)
        salary_cash_from_change = float(payload.salary_cash_from_change or 0)
        salary_cash_from_revenue = float(payload.salary_cash_from_revenue or 0)
        if salary_cash_from_revenue > total_revenue:
            raise HTTPException(
                status_code=400,
                detail="Нельзя взять из выручки на зарплату больше суммы текущей выручки.",
            )
        total_master_salary += salary_cash_from_revenue
        minimum_salary_delta = max(0.0, minimum_salary - total_master_salary)
        total_master_salary += minimum_salary_delta
        if salary_cash_from_change + salary_cash_from_revenue > total_master_salary:
            raise HTTPException(
                status_code=400,
                detail="Сумма из размена и из выручки на зарплату не может быть больше суммы зарплаты.",
            )
        total_cash_remainder += salary_cash_from_change
        total_cash_remainder -= salary_cash_from_revenue
        total_cash_remainder -= minimum_salary_delta
        clean_consumables = [
            ConsumableItem(name=str(item.name or "").strip(), amount=float(item.amount or 0))
            for item in (payload.consumables or [])
            if str(item.name or "").strip() or float(item.amount or 0) > 0
        ]
        for item in clean_consumables:
            if not item.name:
                raise HTTPException(status_code=400, detail="Укажите описание для всех расходников.")
        consumables_total = sum(float(item.amount or 0) for item in clean_consumables)
        total_cash_remainder -= consumables_total
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT report_number
                FROM order_reports
                WHERE report_date = %s
                  AND tenant_id = %s
                  AND warehouse_id = %s
                  AND created_by_uuid = %s
                LIMIT 1
                """,
                (payload.report_date, tenant_id, payload.warehouse_id, created_by_uuid),
            )
            existing_report = cur.fetchone()
            if existing_report is not None:
                raise HTTPException(
                    status_code=409,
                    detail=f"Отчёт за эту дату и склад уже создан: №{int(existing_report[0] or 0)}",
                )
            cur.execute(
                """
                INSERT INTO order_reports (
                  tenant_id,
                  id, report_date, warehouse_id, warehouse_name,
                  total_revenue, total_master_salary, total_cash_remainder,
                  minimum_salary, salary_cash_from_change, salary_cash_from_revenue, created_by_uuid,
                  work_start_time, work_end_time, late_start_reason, early_end_reason, issue_kind,
                  consumables, cash_amount, cashless_amount
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                RETURNING
                  id, report_number, report_date, warehouse_id, warehouse_name,
                  total_revenue, total_master_salary, total_cash_remainder,
                  minimum_salary, salary_cash_from_change, salary_cash_from_revenue,
                  checked_by_admin_uuid, checked_at,
                  created_by_uuid, issue_kind, created_at,
                  work_start_time, work_end_time, late_start_reason, early_end_reason,
                  consumables, cash_amount, cashless_amount
                """,
                (
                    tenant_id,
                    report_id,
                    payload.report_date,
                    payload.warehouse_id,
                    payload.warehouse_name.strip(),
                    total_revenue,
                    total_master_salary,
                    total_cash_remainder,
                    minimum_salary,
                    salary_cash_from_change,
                    salary_cash_from_revenue,
                    created_by_uuid,
                    payload.work_start_time,
                    payload.work_end_time,
                    late_start_reason,
                    early_end_reason,
                    "problem" if is_late_start or is_early_end else None,
                    json.dumps([item.model_dump() for item in clean_consumables], ensure_ascii=False),
                    float(payload.cash_amount or 0),
                    float(payload.cashless_amount or 0),
                ),
            )
            header_row = cur.fetchone()
            automatic_issues: list[str] = []
            if is_late_start:
                automatic_issues.append(
                    f"Позднее начало работы: {payload.work_start_time.strftime('%H:%M')}. Причина: {late_start_reason}"
                )
            if is_early_end:
                automatic_issues.append(
                    f"Раннее окончание работы: {payload.work_end_time.strftime('%H:%M')}. Причина: {early_end_reason}"
                )
            for issue_reason in automatic_issues:
                cur.execute(
                    """
                    INSERT INTO order_report_issue_history
                      (tenant_id, id, report_id, issue_kind, reason, created_by_uuid)
                    VALUES (%s, %s, %s, 'problem', %s, %s)
                    """,
                    (tenant_id, uuid4(), report_id, issue_reason, created_by_uuid),
                )
            out_lines: list[OrderReportLineOut] = []
            all_payload_lines = [
                *(payload.day_rows or []),
                *(payload.old_money_rows or []),
                *buyback_lines,
            ]
            for index, line in enumerate(all_payload_lines):
                cur.execute(
                    """
                    INSERT INTO order_report_lines (
                      tenant_id,
                      id, report_id, order_id, order_number,
                      service_name, service_object_name, work_type_name,
                      revenue, paid_revenue, payment_ledger_entry_ids,
                      cost_price, comment, profit_percent, is_old_order, sort_order, prepayment
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING
                      id, order_id, order_number, service_name, service_object_name, work_type_name,
                      revenue, paid_revenue, cost_price, comment, profit_percent, is_old_order, sort_order,
                      prepayment
                    """,
                    (
                        tenant_id,
                        uuid4(),
                        report_id,
                        line.order_id,
                        line.order_number,
                        line.service_name.strip(),
                        line.service_object_name.strip(),
                        line.work_type_name.strip(),
                        float(line.revenue or 0),
                        float(line.paid_revenue or 0),
                        list(line.payment_ledger_entry_ids or []),
                        float(line.cost_price or 0),
                        line.comment.strip(),
                        int(line.profit_percent or 0),
                        bool(line.is_old_order),
                        index,
                        float(line.prepayment or 0),
                    ),
                )
                row = cur.fetchone()
                out_lines.append(
                    OrderReportLineOut(
                        id=row[0],
                        order_id=row[1],
                        order_number=row[2],
                        service_name=str(row[3] or "").strip(),
                        service_object_name=str(row[4] or "").strip(),
                        work_type_name=str(row[5] or "").strip(),
                        revenue=float(row[6] or 0),
                        paid_revenue=float(row[7] or 0),
                        cost_price=float(row[8] or 0),
                        comment=str(row[9] or "").strip(),
                        profit_percent=int(row[10] or 0),
                        is_old_order=bool(row[11]),
                        sort_order=int(row[12] or 0),
                        prepayment=float(row[13] or 0),
                    )
                )
            ledger_assigned = True
            _assign_report_payments(report_id, all_payload_lines)
            _assign_report_buyback_sales(
                report_id,
                payload.warehouse_id,
                [item.id for item in (payload.buyback_sales or [])],
                sum(line.revenue for line in buyback_lines),
            )
            day_total, day_in_report, missing_orders = _report_day_order_coverage(
                cur, tenant_id, payload.report_date, payload.warehouse_id, out_lines
            )
        summary = _report_summary_from_row(header_row)
        conn.commit()
        return OrderReportDetailOut(
            **summary.model_dump(),
            buyback_sales=_fetch_report_buyback_sales(report_id),
            lines=out_lines,
            day_orders_total_count=day_total,
            day_report_orders_count=day_in_report,
            missing_day_orders=missing_orders,
        )
    except HTTPException:
        if conn is not None:
            conn.rollback()
        if ledger_assigned:
            try:
                _release_report_payments(report_id)
            except Exception:
                pass
        raise
    except errors.UniqueViolation as exc:
        if conn is not None:
            conn.rollback()
        if ledger_assigned:
            try:
                _release_report_payments(report_id)
            except Exception:
                pass
        raise HTTPException(status_code=409, detail="Отчёт за эту дату и склад уже создан") from exc
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        if ledger_assigned:
            try:
                _release_report_payments(report_id)
            except Exception:
                pass
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.get("/reports", response_model=OrderReportListOut)
def list_order_reports(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    report_date: str | None = Query(default=None),
    warehouse_id: UUID | None = Query(default=None),
    created_by_uuid: str | None = Query(default=None),
    checked: bool | None = Query(default=None),
    report_ids: str | None = Query(default=None),
) -> OrderReportListOut:
    conn = None
    try:
        safe_page = max(1, int(page))
        safe_page_size = max(1, min(int(page_size), 100))
        offset = (safe_page - 1) * safe_page_size
        tenant_id = _require_tenant_id(request)
        where_parts: list[str] = ["r.tenant_id = %s"]
        params: list = [tenant_id]
        if not _is_superadmin(request):
            accessible_warehouse_ids = _fetch_accessible_warehouse_ids(request)
            if not accessible_warehouse_ids:
                return OrderReportListOut(items=[], total=0, page=safe_page, page_size=safe_page_size, total_pages=1)
            where_parts.append("r.warehouse_id = ANY(%s::uuid[])")
            params.append(accessible_warehouse_ids)
        if report_date and str(report_date).strip():
            try:
                dt_date.fromisoformat(str(report_date).strip())
            except Exception as exc:
                raise HTTPException(status_code=400, detail="report_date must be YYYY-MM-DD") from exc
            where_parts.append("r.report_date = %s")
            params.append(str(report_date).strip())
        if warehouse_id:
            where_parts.append("r.warehouse_id = %s")
            params.append(warehouse_id)
        if created_by_uuid and str(created_by_uuid).strip():
            _require_superadmin(request)
            where_parts.append("r.created_by_uuid = %s")
            params.append(str(created_by_uuid).strip())
        if checked is not None:
            where_parts.append("r.checked_at IS NOT NULL" if checked else "r.checked_at IS NULL")
        if report_ids and str(report_ids).strip():
            parsed_ids: list[UUID] = []
            for raw_part in str(report_ids).split(","):
                part = str(raw_part or "").strip()
                if not part:
                    continue
                try:
                    parsed_ids.append(UUID(part))
                except Exception as exc:
                    raise HTTPException(status_code=400, detail=f"invalid report_ids value: {part}") from exc
            if parsed_ids:
                where_parts.append("r.id = ANY(%s::uuid[])")
                params.append(parsed_ids)
        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM order_reports r {where_sql}", tuple(params))
            total = int(cur.fetchone()[0] or 0)
            cur.execute(
                """
                SELECT
                  r.id, r.report_number, r.report_date, r.warehouse_id, r.warehouse_name,
                  r.total_revenue, r.total_master_salary, r.total_cash_remainder,
                  r.minimum_salary, r.salary_cash_from_change, r.salary_cash_from_revenue,
                  r.checked_by_admin_uuid, r.checked_at,
                  r.created_by_uuid, r.issue_kind, r.created_at,
                  r.work_start_time, r.work_end_time, r.late_start_reason, r.early_end_reason,
                  r.consumables, r.cash_amount, r.cashless_amount
                  FROM order_reports r
                  """
                + where_sql
                + """
                ORDER BY r.created_at DESC, r.report_number DESC
                LIMIT %s OFFSET %s
                """,
                tuple(params + [safe_page_size, offset]),
            )
            rows = cur.fetchall()
        items = [_report_summary_from_row(row) for row in rows]
        total_pages = (total + safe_page_size - 1) // safe_page_size if total else 1
        return OrderReportListOut(
            items=items,
            total=total,
            page=safe_page,
            page_size=safe_page_size,
            total_pages=total_pages,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.get("/reports/{report_id}", response_model=OrderReportDetailOut)
def get_order_report(report_id: UUID, request: Request) -> OrderReportDetailOut:
    conn = None
    try:
        tenant_id = _require_tenant_id(request)
        conn = get_connection()
        with conn.cursor() as cur:
            _ensure_report_access(cur, request, report_id)
            cur.execute(
                """
                SELECT
                  r.id, r.report_number, r.report_date, r.warehouse_id, r.warehouse_name,
                  r.total_revenue, r.total_master_salary, r.total_cash_remainder,
                  r.minimum_salary, r.salary_cash_from_change, r.salary_cash_from_revenue,
                  r.checked_by_admin_uuid, r.checked_at,
                  r.created_by_uuid, r.issue_kind, r.created_at,
                  r.work_start_time, r.work_end_time, r.late_start_reason, r.early_end_reason,
                  r.consumables, r.cash_amount, r.cashless_amount
                  FROM order_reports r
                  WHERE r.id = %s AND r.tenant_id = %s
                LIMIT 1
                """,
                (report_id, tenant_id),
            )
            header_row = cur.fetchone()
            if header_row is None:
                raise HTTPException(status_code=404, detail="report not found")
            cur.execute(
                """
                SELECT
                  id, order_id, order_number, service_name, service_object_name, work_type_name,
                  revenue, paid_revenue, cost_price, comment, profit_percent, is_old_order, sort_order,
                  prepayment
                FROM order_report_lines
                WHERE report_id = %s AND tenant_id = %s
                ORDER BY is_old_order ASC, sort_order ASC, order_number ASC NULLS LAST
                """,
                (report_id, tenant_id),
            )
            line_rows = cur.fetchall()
            lines = [
                OrderReportLineOut(
                    id=row[0],
                    order_id=row[1],
                    order_number=row[2],
                    service_name=str(row[3] or "").strip(),
                    service_object_name=str(row[4] or "").strip(),
                    work_type_name=str(row[5] or "").strip(),
                    revenue=float(row[6] or 0),
                    paid_revenue=float(row[7] or 0),
                    cost_price=float(row[8] or 0),
                    comment=str(row[9] or "").strip(),
                    profit_percent=int(row[10] or 0),
                    is_old_order=bool(row[11]),
                    sort_order=int(row[12] or 0),
                    prepayment=float(row[13] or 0),
                )
                for row in line_rows
            ]
            day_total, day_in_report, missing_orders = _report_day_order_coverage(cur, tenant_id, header_row[2], header_row[3], lines)
        summary = _report_summary_from_row(header_row)
        return OrderReportDetailOut(
            **summary.model_dump(),
            buyback_sales=_fetch_report_buyback_sales(report_id),
            lines=lines,
            day_orders_total_count=day_total,
            day_report_orders_count=day_in_report,
            missing_day_orders=missing_orders,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.get("/creators/options", response_model=list[UserLiteOut])
def list_report_creator_options(request: Request, q: str | None = None) -> list[UserLiteOut]:
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="forbidden: admin role required")
    conn = None
    try:
        tenant_id = _require_tenant_id(request)
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT created_by_uuid
                FROM order_reports
                WHERE tenant_id = %s
                  AND created_by_uuid IS NOT NULL
                  AND created_by_uuid <> ''
                ORDER BY created_by_uuid
                """,
                (tenant_id,),
            )
            rows = cur.fetchall()
        term = str(q or "").strip().lower()
        out: list[UserLiteOut] = []
        for row in rows:
            user_uuid = str(row[0] or "").strip()
            if not user_uuid:
                continue
            try:
                payload = _fetch_keycloak_user(user_uuid)
            except Exception:
                continue
            item = _user_lite_from_keycloak_payload(user_uuid, payload)
            haystack = f"{item.full_name} {item.username} {item.email}".lower()
            if term and term not in haystack:
                continue
            out.append(
                UserLiteOut(
                    user_uuid=item.user_uuid,
                    username=item.username,
                    email=item.email,
                    full_name=item.full_name,
                )
            )
        out.sort(key=lambda item: (item.full_name.lower(), item.email.lower(), item.username.lower()))
        return out[:50]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.get("/summary", response_model=ReportSummaryOut)
def get_report_summary(
    request: Request,
    date_from: str = Query(...),
    date_to: str = Query(...),
    warehouse_id: UUID | None = Query(default=None),
    created_by_uuid: str | None = Query(default=None),
) -> ReportSummaryOut:
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="forbidden: admin role required")
    date_from_s = str(date_from).strip()
    date_to_s = str(date_to).strip()
    try:
        dt_date.fromisoformat(date_from_s)
        dt_date.fromisoformat(date_to_s)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="date_from/date_to must be YYYY-MM-DD") from exc
    if date_to_s < date_from_s:
        raise HTTPException(status_code=400, detail="date_to must not be before date_from")

    conn = None
    try:
        tenant_id = _require_tenant_id(request)
        report_where = ["r.tenant_id = %s", "r.report_date >= %s", "r.report_date <= %s"]
        report_params: list = [tenant_id, date_from_s, date_to_s]
        order_where = [
            "o.tenant_id = %s",
            "o.created_at >= (%s::date::timestamp AT TIME ZONE %s)",
            "o.created_at < ((%s::date::timestamp + INTERVAL '1 day') AT TIME ZONE %s)",
        ]
        order_params: list = [tenant_id, date_from_s, BUSINESS_TIMEZONE, date_to_s, BUSINESS_TIMEZONE]

        if not _is_superadmin(request):
            accessible_warehouse_ids = _fetch_accessible_warehouse_ids(request)
            if not accessible_warehouse_ids:
                return ReportSummaryOut(date_from=date_from_s, date_to=date_to_s)
            report_where.append("r.warehouse_id = ANY(%s::uuid[])")
            report_params.append(accessible_warehouse_ids)
            order_where.append("o.warehouse_id = ANY(%s::uuid[])")
            order_params.append(accessible_warehouse_ids)

        if warehouse_id:
            report_where.append("r.warehouse_id = %s")
            report_params.append(warehouse_id)
            order_where.append("o.warehouse_id = %s")
            order_params.append(warehouse_id)

        if created_by_uuid and str(created_by_uuid).strip():
            report_where.append("r.created_by_uuid = %s")
            report_params.append(str(created_by_uuid).strip())
            order_where.append("o.created_by_uuid = %s")
            order_params.append(str(created_by_uuid).strip())

        report_where_sql = "WHERE " + " AND ".join(report_where)
        order_where_sql = "WHERE " + " AND ".join(order_where)

        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                  COUNT(*),
                  COALESCE(SUM(r.total_revenue), 0),
                  COALESCE(SUM(r.total_master_salary), 0),
                  COALESCE(SUM(r.total_cash_remainder), 0)
                FROM order_reports r
                {report_where_sql}
                """,
                tuple(report_params),
            )
            reports_count, reports_revenue, total_master_salary, total_cash_remainder = cur.fetchone()

            cur.execute(
                f"""
                SELECT COUNT(DISTINCT l.order_id), COALESCE(SUM(l.cost_price), 0)
                FROM order_report_lines l
                JOIN order_reports r ON r.id = l.report_id
                {report_where_sql}
                """,
                tuple(report_params),
            )
            reports_orders_count, total_cost_price = cur.fetchone()

            cur.execute(f"SELECT o.id FROM orders o {order_where_sql}", tuple(order_params))
            order_ids = [str(row[0]) for row in cur.fetchall()]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()

    all_orders_revenue = 0.0
    if order_ids:
        finance_summary = _finance_request("/finance/revenue-summary", {"order_uuids": order_ids})
        all_orders_revenue = float(finance_summary.get("total_received") or 0)

    return ReportSummaryOut(
        date_from=date_from_s,
        date_to=date_to_s,
        reports_count=int(reports_count or 0),
        reports_orders_count=int(reports_orders_count or 0),
        reports_revenue=float(reports_revenue or 0),
        total_master_salary=float(total_master_salary or 0),
        total_cost_price=float(total_cost_price or 0),
        total_cash_remainder=float(total_cash_remainder or 0),
        all_orders_count=len(order_ids),
        all_orders_revenue=all_orders_revenue,
    )


@router.get("/problem-reminders/blocking", response_model=list[OrderReportProblemReminderOut])
def list_blocking_report_problems(request: Request) -> list[OrderReportProblemReminderOut]:
    """Проблемные отчёты, просроченные сверх report_block_after_days — блокируют только admin/superadmin."""
    if not _is_admin(request):
        return []
    conn = None
    try:
        user_uuid = _require_user_uuid(request)
        tenant_id = _require_tenant_id(request)
        where_parts = ["r.tenant_id = %s", "r.issue_kind = 'problem'"]
        params: list = [tenant_id]
        if not _is_superadmin(request):
            accessible_warehouse_ids = _fetch_accessible_warehouse_ids(request)
            if not accessible_warehouse_ids:
                return []
            where_parts.append("r.warehouse_id = ANY(%s::uuid[])")
            params.append(accessible_warehouse_ids)
        where_sql = f"WHERE {' AND '.join(where_parts)}"
        conn = get_connection()
        with conn.cursor() as cur:
            settings = _get_problem_settings(cur)
            cur.execute(
                """
                SELECT
                  r.id, r.report_number, r.report_date, r.warehouse_id, r.warehouse_name,
                  r.created_by_uuid, COALESCE(MAX(h.created_at), r.created_at) AS problem_since,
                  GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (NOW() - COALESCE(MAX(h.created_at), r.created_at))) / 86400)::int) AS days_overdue
                FROM order_reports r
                LEFT JOIN order_report_issue_history h ON h.report_id = r.id AND h.tenant_id = r.tenant_id
                """
                + where_sql
                + """
                GROUP BY r.id, r.report_number, r.report_date, r.warehouse_id, r.warehouse_name, r.created_by_uuid, r.created_at
                HAVING GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (NOW() - COALESCE(MAX(h.created_at), r.created_at))) / 86400)::int) >= %s
                ORDER BY problem_since ASC, r.report_number ASC
                LIMIT 1
                """,
                tuple(params + [settings.report_block_after_days]),
            )
            rows = cur.fetchall()
            should_show = _apply_block_cooldown(
                cur, user_uuid, "report", settings.admin_block_cooldown_minutes, bool(rows)
            )
        conn.commit()
        if not rows or not should_show:
            return []
        return [
            OrderReportProblemReminderOut(
                report_id=row[0],
                report_number=int(row[1] or 0),
                report_date=row[2].isoformat(),
                warehouse_id=row[3],
                warehouse_name=str(row[4] or "").strip(),
                created_by_uuid=row[5],
                created_by_name=_user_display_name_from_uuid(row[5]),
                problem_since=row[6].isoformat(),
                days_overdue=int(row[7] or 0),
            )
            for row in rows
        ]
    except HTTPException:
        raise
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.post("/problem-reminders/blocking/ack")
def ack_blocking_report_problem(request: Request) -> dict:
    """Admin ответил на показанную ему одну блокирующую проблему отчёта — cooldown начинается сейчас."""
    if not _is_admin(request):
        return {"status": "ok"}
    conn = None
    try:
        user_uuid = _require_user_uuid(request)
        conn = get_connection()
        with conn.cursor() as cur:
            _mark_block_cleared(cur, user_uuid, "report")
        conn.commit()
        return {"status": "ok"}
    except HTTPException:
        if conn is not None:
            conn.rollback()
        raise
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.get("/problem-reminders", response_model=list[OrderReportProblemReminderOut])
def list_problem_report_reminders(request: Request, limit: int = 20) -> list[OrderReportProblemReminderOut]:
    conn = None
    try:
        safe_limit = max(1, min(int(limit), 1000))
        tenant_id = _require_tenant_id(request)
        where_parts = ["r.tenant_id = %s", "r.issue_kind = 'problem'"]
        params: list = [tenant_id]
        if not _is_superadmin(request):
            accessible_warehouse_ids = _fetch_accessible_warehouse_ids(request)
            if not accessible_warehouse_ids:
                return []
            where_parts.append("r.warehouse_id = ANY(%s::uuid[])")
            params.append(accessible_warehouse_ids)
        where_sql = f"WHERE {' AND '.join(where_parts)}"
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                  r.id, r.report_number, r.report_date, r.warehouse_id, r.warehouse_name,
                  r.created_by_uuid, COALESCE(MAX(h.created_at), r.created_at) AS problem_since,
                  GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (NOW() - COALESCE(MAX(h.created_at), r.created_at))) / 86400)::int)
                FROM order_reports r
                LEFT JOIN order_report_issue_history h ON h.report_id = r.id AND h.tenant_id = r.tenant_id
                """
                + where_sql
                + """
                GROUP BY r.id, r.report_number, r.report_date, r.warehouse_id, r.warehouse_name, r.created_by_uuid, r.created_at
                ORDER BY problem_since ASC, r.report_number ASC
                LIMIT %s
                """,
                tuple(params + [safe_limit]),
            )
            rows = cur.fetchall()
        return [
            OrderReportProblemReminderOut(
                report_id=row[0],
                report_number=int(row[1] or 0),
                report_date=row[2].isoformat(),
                warehouse_id=row[3],
                warehouse_name=str(row[4] or "").strip(),
                created_by_uuid=row[5],
                created_by_name=_user_display_name_from_uuid(row[5]),
                problem_since=row[6].isoformat(),
                days_overdue=int(row[7] or 0),
            )
            for row in rows
        ]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.post("/reports/{report_id}/issues", response_model=OrderReportIssueHistoryOut, status_code=201)
def create_order_report_issue(
    report_id: UUID, payload: OrderReportIssueCreateIn, request: Request
) -> OrderReportIssueHistoryOut:
    conn = None
    try:
        reason = payload.reason.strip()
        issue_kind = str(payload.issue_kind or "").strip().lower()
        if issue_kind != "problem":
            raise HTTPException(status_code=400, detail="only problem issue_kind is supported")
        if not reason:
            raise HTTPException(status_code=400, detail="reason must not be empty")
        user_uuid = _require_user_uuid(request)
        tenant_id = _require_tenant_id(request)
        conn = get_connection()
        with conn.cursor() as cur:
            _ensure_report_access(cur, request, report_id)
            cur.execute("UPDATE order_reports SET issue_kind = %s WHERE id = %s AND tenant_id = %s", (issue_kind, report_id, tenant_id))
            cur.execute(
                """
                INSERT INTO order_report_issue_history (tenant_id, id, report_id, issue_kind, reason, created_by_uuid)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id, issue_kind, reason, created_by_uuid, created_at
                """,
                (tenant_id, uuid4(), report_id, issue_kind, reason, user_uuid),
            )
            row = cur.fetchone()
        conn.commit()
        return OrderReportIssueHistoryOut(
            id=row[0],
            issue_kind=str(row[1] or "").strip(),
            reason=str(row[2] or "").strip(),
            created_by_uuid=row[3],
            created_by_name=_user_display_name_from_uuid(row[3]),
            created_at=row[4].isoformat(),
        )
    except HTTPException:
        if conn is not None:
            conn.rollback()
        raise
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.get("/reports/{report_id}/issues", response_model=list[OrderReportIssueHistoryOut])
def list_order_report_issues(report_id: UUID, request: Request, limit: int = 100) -> list[OrderReportIssueHistoryOut]:
    conn = None
    try:
        safe_limit = max(1, min(int(limit), 500))
        tenant_id = _require_tenant_id(request)
        conn = get_connection()
        with conn.cursor() as cur:
            _ensure_report_access(cur, request, report_id)
            cur.execute(
                """
                SELECT id, issue_kind, reason, created_by_uuid, created_at
                FROM order_report_issue_history
                WHERE report_id = %s AND tenant_id = %s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (report_id, tenant_id, safe_limit),
            )
            rows = cur.fetchall()
        return [
            OrderReportIssueHistoryOut(
                id=row[0],
                issue_kind=str(row[1] or "").strip(),
                reason=str(row[2] or "").strip(),
                created_by_uuid=row[3],
                created_by_name=_user_display_name_from_uuid(row[3]),
                created_at=row[4].isoformat(),
            )
            for row in rows
        ]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.put("/reports/{report_id}/issue-kind", response_model=OrderReportSummaryOut)
def update_order_report_issue_kind(
    report_id: UUID, payload: OrderReportIssueKindUpdateIn, request: Request
) -> OrderReportSummaryOut:
    conn = None
    try:
        next_issue_kind = str(payload.issue_kind or "").strip().lower() or None
        if next_issue_kind not in {None, "problem"}:
            raise HTTPException(status_code=400, detail="only problem issue_kind is supported")
        tenant_id = _require_tenant_id(request)
        conn = get_connection()
        with conn.cursor() as cur:
            _ensure_report_access(cur, request, report_id)
            cur.execute("SELECT issue_kind FROM order_reports WHERE id = %s AND tenant_id = %s", (report_id, tenant_id))
            current = cur.fetchone()
            if current is None:
                raise HTTPException(status_code=404, detail="report not found")
            current_issue_kind = str(current[0] or "").strip().lower() or None
            if current_issue_kind == "problem" and next_issue_kind is None and not _is_admin(request):
                raise HTTPException(status_code=403, detail="forbidden: admin role required")
            cur.execute(
                """
                UPDATE order_reports
                SET issue_kind = %s
                WHERE id = %s AND tenant_id = %s
                RETURNING
                  id, report_number, report_date, warehouse_id, warehouse_name,
                  total_revenue, total_master_salary, total_cash_remainder,
                  minimum_salary, salary_cash_from_change, salary_cash_from_revenue,
                  checked_by_admin_uuid, checked_at,
                  created_by_uuid, issue_kind, created_at,
                  work_start_time, work_end_time, late_start_reason, early_end_reason,
                  consumables, cash_amount, cashless_amount
                  """,
                  (next_issue_kind, report_id, tenant_id),
            )
            row = cur.fetchone()
        conn.commit()
        return _report_summary_from_row(row)
    except HTTPException:
        if conn is not None:
            conn.rollback()
        raise
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.put("/reports/{report_id}/check", response_model=OrderReportSummaryOut)
def update_order_report_check(
    report_id: UUID, payload: OrderReportCheckUpdateIn, request: Request
) -> OrderReportSummaryOut:
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="forbidden: admin role required")
    conn = None
    try:
        admin_uuid = _require_user_uuid(request)
        tenant_id = _require_tenant_id(request)
        conn = get_connection()
        with conn.cursor() as cur:
            _ensure_report_access(cur, request, report_id)
            cur.execute(
                """
                UPDATE order_reports
                SET checked_by_admin_uuid = CASE WHEN %s THEN %s ELSE NULL END,
                    checked_at = CASE WHEN %s THEN now() ELSE NULL END
                WHERE id = %s AND tenant_id = %s
                RETURNING
                  id, report_number, report_date, warehouse_id, warehouse_name,
                  total_revenue, total_master_salary, total_cash_remainder,
                  minimum_salary, salary_cash_from_change, salary_cash_from_revenue,
                  checked_by_admin_uuid, checked_at,
                  created_by_uuid, issue_kind, created_at,
                  work_start_time, work_end_time, late_start_reason, early_end_reason,
                  consumables, cash_amount, cashless_amount
                  """,
                  (payload.checked, admin_uuid, payload.checked, report_id, tenant_id),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="report not found")
        conn.commit()
        return _report_summary_from_row(row)
    except HTTPException:
        if conn is not None:
            conn.rollback()
        raise
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.delete("/reports/{report_id}", status_code=204)
def delete_order_report(report_id: UUID, request: Request) -> None:
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="forbidden: admin role required")
    conn = None
    try:
        tenant_id = _require_tenant_id(request)
        conn = get_connection()
        with conn.cursor() as cur:
            _ensure_report_access(cur, request, report_id)
            cur.execute("DELETE FROM order_reports WHERE id = %s AND tenant_id = %s", (report_id, tenant_id))
            if cur.rowcount < 1:
                raise HTTPException(status_code=404, detail="report not found")
        _release_report_payments(report_id)
        conn.commit()
    except HTTPException:
        if conn is not None:
            conn.rollback()
        raise
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.post("/reports/{report_id}/comments", response_model=OrderReportCommentHistoryOut, status_code=201)
def create_order_report_comment(
    report_id: UUID, payload: OrderReportCommentCreateIn, request: Request
) -> OrderReportCommentHistoryOut:
    conn = None
    try:
        comment = payload.comment.strip()
        if not comment:
            raise HTTPException(status_code=400, detail="comment must not be empty")
        user_uuid = _require_user_uuid(request)
        tenant_id = _require_tenant_id(request)
        conn = get_connection()
        with conn.cursor() as cur:
            _ensure_report_access(cur, request, report_id)
            cur.execute(
                """
                INSERT INTO order_report_comment_history (tenant_id, id, report_id, comment, created_by_uuid)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, comment, created_by_uuid, created_at
                """,
                (tenant_id, uuid4(), report_id, comment, user_uuid),
            )
            row = cur.fetchone()
        conn.commit()
        return OrderReportCommentHistoryOut(
            id=row[0],
            comment=str(row[1] or "").strip(),
            created_by_uuid=row[2],
            created_by_name=_user_display_name_from_uuid(row[2]),
            created_at=row[3].isoformat(),
        )
    except HTTPException:
        if conn is not None:
            conn.rollback()
        raise
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()


@router.get("/reports/{report_id}/comments", response_model=list[OrderReportCommentHistoryOut])
def list_order_report_comments(
    report_id: UUID, request: Request, limit: int = 100
) -> list[OrderReportCommentHistoryOut]:
    conn = None
    try:
        safe_limit = max(1, min(int(limit), 500))
        tenant_id = _require_tenant_id(request)
        conn = get_connection()
        with conn.cursor() as cur:
            _ensure_report_access(cur, request, report_id)
            cur.execute(
                """
                SELECT id, comment, created_by_uuid, created_at
                FROM order_report_comment_history
                WHERE report_id = %s AND tenant_id = %s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (report_id, tenant_id, safe_limit),
            )
            rows = cur.fetchall()
        return [
            OrderReportCommentHistoryOut(
                id=row[0],
                comment=str(row[1] or "").strip(),
                created_by_uuid=row[2],
                created_by_name=_user_display_name_from_uuid(row[2]),
                created_at=row[3].isoformat(),
            )
            for row in rows
        ]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()
