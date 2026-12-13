import json
import os
import time
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal
from urllib.parse import urlencode
from urllib.request import Request as UrlRequest, urlopen

import psycopg
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from app.manifests import MANIFEST


def env(name: str, default: str | None = None) -> str:
    val = os.getenv(name, default)
    if val is None or val == "":
        raise RuntimeError(f"Missing env var: {name}")
    return val


DATABASE_URL = env("DATABASE_URL")
KEYCLOAK_INTERNAL_URL = os.getenv("KEYCLOAK_INTERNAL_URL", "http://keycloak:8080")
KEYCLOAK_REALM = os.getenv("KEYCLOAK_REALM", "hubcrm")
KEYCLOAK_ADMIN_USER = os.getenv("KEYCLOAK_ADMIN", "admin")
KEYCLOAK_ADMIN_PASSWORD = os.getenv("KEYCLOAK_ADMIN_PASSWORD", "admin")
BUSINESS_TIMEZONE = "Europe/Moscow"


def db() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, autocommit=True)


def init_db() -> None:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS price_rules (
              work_type_uuid UUID PRIMARY KEY,
              amount NUMERIC NOT NULL,
              currency TEXT NOT NULL DEFAULT 'RUB',
              updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS order_finance_lines (
              id UUID PRIMARY KEY,
              order_uuid UUID NOT NULL,
              work_type_uuid UUID NOT NULL,
              amount NUMERIC NOT NULL,
              prepayment NUMERIC,
              cost_price NUMERIC,
              currency TEXT NOT NULL DEFAULT 'RUB',
              payment_method TEXT NOT NULL DEFAULT 'cash',
              source TEXT NOT NULL DEFAULT 'manual',
              updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
              UNIQUE(order_uuid, work_type_uuid)
            );
            """
        )
        cur.execute(
            """
            ALTER TABLE order_finance_lines
            ADD COLUMN IF NOT EXISTS payment_method TEXT NOT NULL DEFAULT 'cash';
            """
        )
        cur.execute(
            """
            ALTER TABLE order_finance_lines
            ALTER COLUMN payment_method DROP NOT NULL;
            """
        )
        cur.execute(
            """
            ALTER TABLE order_finance_lines
            ADD COLUMN IF NOT EXISTS is_paid BOOLEAN NOT NULL DEFAULT FALSE;
            """
        )
        cur.execute(
            """
            ALTER TABLE order_finance_lines
            ADD COLUMN IF NOT EXISTS prepayment NUMERIC;
            """
        )
        cur.execute(
            """
            ALTER TABLE order_finance_lines
            ADD COLUMN IF NOT EXISTS cost_price NUMERIC;
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS order_finance_line_history (
              id UUID PRIMARY KEY,
              order_uuid UUID NOT NULL,
              work_type_uuid UUID NOT NULL,
              old_amount NUMERIC,
              new_amount NUMERIC,
              old_prepayment NUMERIC,
              new_prepayment NUMERIC,
              old_cost_price NUMERIC,
              new_cost_price NUMERIC,
              old_is_paid BOOLEAN,
              new_is_paid BOOLEAN,
              old_payment_method TEXT,
              new_payment_method TEXT,
              changed_by_uuid TEXT,
              changed_by_name TEXT NOT NULL DEFAULT '',
              changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_finance_line_history_order_changed_at
            ON order_finance_line_history(order_uuid, changed_at DESC);
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS order_payment_ledger_entries (
              id UUID PRIMARY KEY,
              order_uuid UUID NOT NULL,
              work_type_uuid UUID NOT NULL,
              finance_history_id UUID UNIQUE,
              delta_amount NUMERIC NOT NULL CHECK (delta_amount <> 0),
              entry_kind TEXT NOT NULL,
              occurred_at TIMESTAMPTZ NOT NULL,
              report_id UUID,
              reported_at TIMESTAMPTZ,
              created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_payment_ledger_unreported_occurred
            ON order_payment_ledger_entries(occurred_at)
            WHERE report_id IS NULL;
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_payment_ledger_report
            ON order_payment_ledger_entries(report_id)
            WHERE report_id IS NOT NULL;
            """
        )
        cur.execute(
            """
            INSERT INTO order_payment_ledger_entries (
              id, order_uuid, work_type_uuid, finance_history_id,
              delta_amount, entry_kind, occurred_at
            )
            SELECT
              gen_random_uuid(), h.order_uuid, h.work_type_uuid, h.id,
              received.new_value - received.old_value,
              CASE
                WHEN (received.new_value - received.old_value) < 0 THEN 'refund'
                WHEN h.old_is_paid IS DISTINCT FROM TRUE AND h.new_is_paid = TRUE THEN 'completion'
                WHEN h.new_is_paid IS DISTINCT FROM TRUE THEN 'prepayment'
                ELSE 'adjustment'
              END,
              h.changed_at
            FROM order_finance_line_history h
            CROSS JOIN LATERAL (
              SELECT
                CASE WHEN h.old_is_paid = TRUE THEN COALESCE(h.old_amount, 0) ELSE COALESCE(h.old_prepayment, 0) END,
                CASE WHEN h.new_is_paid = TRUE THEN COALESCE(h.new_amount, 0) ELSE COALESCE(h.new_prepayment, 0) END
            ) AS received(old_value, new_value)
            WHERE received.new_value <> received.old_value
            ON CONFLICT (finance_history_id) DO NOTHING;
            """
        )
        cur.execute(
            """
            ALTER TABLE order_finance_line_history
            ADD COLUMN IF NOT EXISTS old_prepayment NUMERIC;
            """
        )
        cur.execute(
            """
            ALTER TABLE order_finance_line_history
            ADD COLUMN IF NOT EXISTS new_prepayment NUMERIC;
            """
        )
        cur.execute(
            """
            ALTER TABLE order_finance_line_history
            ADD COLUMN IF NOT EXISTS old_cost_price NUMERIC;
            """
        )
        cur.execute(
            """
            ALTER TABLE order_finance_line_history
            ADD COLUMN IF NOT EXISTS new_cost_price NUMERIC;
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS buyback_finance_lines (
              id UUID PRIMARY KEY,
              deal_uuid UUID NOT NULL UNIQUE,
              amount NUMERIC NOT NULL,
              currency TEXT NOT NULL DEFAULT 'RUB',
              payment_method TEXT NOT NULL DEFAULT 'cashbox',
              updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS buyback_finance_line_history (
              id UUID PRIMARY KEY,
              deal_uuid UUID NOT NULL,
              old_amount NUMERIC,
              new_amount NUMERIC,
              old_payment_method TEXT,
              new_payment_method TEXT,
              changed_by_uuid TEXT,
              changed_by_name TEXT NOT NULL DEFAULT '',
              changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_buyback_finance_history_deal_changed_at
            ON buyback_finance_line_history(deal_uuid, changed_at DESC);
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS buyback_sales (
              id UUID PRIMARY KEY,
              deal_uuid UUID NOT NULL UNIQUE,
              deal_number BIGINT,
              deal_title TEXT NOT NULL DEFAULT '',
              sale_amount NUMERIC NOT NULL,
              cost_amount NUMERIC NOT NULL DEFAULT 0,
              currency TEXT NOT NULL DEFAULT 'RUB',
              payment_method TEXT NOT NULL DEFAULT 'cashbox',
              warehouse_id UUID NOT NULL,
              sold_by_uuid TEXT,
              sold_by_name TEXT NOT NULL DEFAULT '',
              sold_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
              report_id UUID,
              reported_at TIMESTAMPTZ
            );
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_buyback_sales_warehouse_report
            ON buyback_sales(warehouse_id, report_id);
            """
            )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS finance_settings (
              key TEXT PRIMARY KEY,
              value JSONB NOT NULL DEFAULT '[]'::jsonb,
              updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )


class PriceRuleIn(BaseModel):
    amount: float
    currency: str = Field(default="RUB", min_length=1, max_length=8)


class PriceRuleOut(BaseModel):
    work_type_uuid: uuid.UUID
    amount: float
    currency: str
    updated_at: datetime


class OrderFinanceLineIn(BaseModel):
    order_uuid: uuid.UUID
    work_type_uuid: uuid.UUID
    amount: float | None = None
    prepayment: float | None = None
    cost_price: float | None = None
    currency: str | None = None
    payment_method: Literal["card", "cash"] | None = None
    is_paid: bool | None = None
    payment_event: Literal["additional_payment", "adjustment"] | None = None


class OrderFinanceLineOut(BaseModel):
    id: uuid.UUID
    order_uuid: uuid.UUID
    work_type_uuid: uuid.UUID
    amount: float
    prepayment: float | None = None
    cost_price: float | None = None
    currency: str
    payment_method: Literal["card", "cash"] | None
    is_paid: bool
    source: str
    updated_at: datetime


class OrderFinanceStatusOut(BaseModel):
    order_uuid: uuid.UUID
    has_lines: bool
    is_paid: bool
    total_amount: float
    can_issue: bool


class FinanceLineHistoryOut(BaseModel):
    id: uuid.UUID
    order_uuid: uuid.UUID
    work_type_uuid: uuid.UUID
    old_amount: float | None = None
    new_amount: float | None = None
    old_prepayment: float | None = None
    new_prepayment: float | None = None
    old_cost_price: float | None = None
    new_cost_price: float | None = None
    old_is_paid: bool | None = None
    new_is_paid: bool | None = None
    old_payment_method: str | None = None
    new_payment_method: str | None = None
    changed_by_uuid: str | None = None
    changed_by_name: str = ""
    changed_at: datetime


class FinanceChangedOrderOut(BaseModel):
    order_uuid: uuid.UUID
    changed_at: datetime


class RevenueSummaryIn(BaseModel):
    order_uuids: list[uuid.UUID] = Field(default_factory=list)


class RevenueSummaryOut(BaseModel):
    total_received: float = 0
    total_cost_price: float = 0
    orders_with_finance: int = 0


class PaymentLedgerEntryOut(BaseModel):
    id: uuid.UUID
    order_uuid: uuid.UUID
    work_type_uuid: uuid.UUID
    delta_amount: float
    entry_kind: str
    occurred_at: datetime
    report_id: uuid.UUID | None = None


class PaymentLedgerEntryRefIn(BaseModel):
    ledger_entry_id: uuid.UUID
    order_uuid: uuid.UUID


class PaymentLedgerOrderTotalIn(BaseModel):
    order_uuid: uuid.UUID
    amount: float


class PaymentLedgerAssignIn(BaseModel):
    report_id: uuid.UUID
    entries: list[PaymentLedgerEntryRefIn] = Field(default_factory=list)
    expected_totals: list[PaymentLedgerOrderTotalIn] = Field(default_factory=list)


class PaymentLedgerAssignOut(BaseModel):
    assigned_count: int


class BuybackFinanceLineIn(BaseModel):
    deal_uuid: uuid.UUID
    amount: float
    currency: str = Field(default="RUB", min_length=1, max_length=8)
    payment_method: Literal["cashbox", "online_transfer"]


class BuybackFinanceLineOut(BaseModel):
    id: uuid.UUID
    deal_uuid: uuid.UUID
    amount: float
    currency: str
    payment_method: Literal["cashbox", "online_transfer"]
    updated_at: datetime


class BuybackFinanceHistoryOut(BaseModel):
    id: uuid.UUID
    deal_uuid: uuid.UUID
    old_amount: float | None = None
    new_amount: float | None = None
    old_payment_method: str | None = None
    new_payment_method: str | None = None
    changed_by_uuid: str | None = None
    changed_by_name: str = ""
    changed_at: datetime


class BuybackSaleIn(BaseModel):
    deal_uuid: uuid.UUID
    deal_number: int | None = None
    deal_title: str = Field(default="", max_length=255)
    sale_amount: float = Field(ge=0)
    cost_amount: float = Field(default=0, ge=0)
    currency: str = Field(default="RUB", min_length=1, max_length=8)
    payment_method: Literal["cashbox", "online_transfer"] = "cashbox"
    warehouse_id: uuid.UUID


class BuybackSaleOut(BaseModel):
    id: uuid.UUID
    deal_uuid: uuid.UUID
    deal_number: int | None = None
    deal_title: str = ""
    sale_amount: float
    cost_amount: float
    currency: str
    payment_method: Literal["cashbox", "online_transfer"]
    warehouse_id: uuid.UUID
    sold_by_uuid: str | None = None
    sold_by_name: str = ""
    sold_at: datetime
    report_id: uuid.UUID | None = None


class BuybackSaleAssignIn(BaseModel):
    report_id: uuid.UUID
    warehouse_id: uuid.UUID
    sale_ids: list[uuid.UUID] = Field(default_factory=list)
    expected_total: float = 0


class BuybackSaleAssignOut(BaseModel):
    assigned_count: int


class FinanceSettingsOut(BaseModel):
    money_visible_related_modules: list[str] = Field(default_factory=list)


class FinanceSettingsIn(BaseModel):
    money_visible_related_modules: list[str] = Field(default_factory=list)


app = FastAPI(title="finance", version="0.1.0")


def _received_amount(is_paid: bool | None, amount, prepayment) -> Decimal:
    value = amount if is_paid else prepayment
    return Decimal(str(value or 0))


def _payment_entry_kind(
    old_is_paid: bool | None,
    new_is_paid: bool,
    delta: Decimal,
    payment_event: str | None,
) -> str:
    if delta < 0:
        return "refund"
    if old_is_paid is not True and new_is_paid:
        return "completion"
    if not new_is_paid:
        return "prepayment"
    if payment_event not in {"additional_payment", "adjustment"}:
        raise HTTPException(
            status_code=400,
            detail="Укажите тип увеличения суммы: доплата или корректировка.",
        )
    return payment_event


@app.on_event("startup")
def _startup() -> None:
    for _ in range(60):
        try:
            init_db()
            return
        except Exception:
            time.sleep(1)
    raise RuntimeError("finance-db not ready")


def _normalize_module_names(values: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in values or []:
        name = str(raw or "").strip().lower()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return out


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "finance"}


@app.get("/")
def root() -> dict[str, str]:
    return {"service": "finance", "bounded_context": "finance", "status": "running"}


@app.get("/manifest")
def manifest() -> dict:
    return MANIFEST


@app.get("/finance/settings", response_model=FinanceSettingsOut)
def get_finance_settings() -> FinanceSettingsOut:
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT value FROM finance_settings WHERE key = 'money_visible_related_modules'")
        row = cur.fetchone()
    if not row:
        return FinanceSettingsOut(money_visible_related_modules=[])
    value = row[0]
    if not isinstance(value, list):
        return FinanceSettingsOut(money_visible_related_modules=[])
    return FinanceSettingsOut(money_visible_related_modules=_normalize_module_names(value))


@app.put("/finance/settings", response_model=FinanceSettingsOut)
def update_finance_settings(body: FinanceSettingsIn) -> FinanceSettingsOut:
    normalized = _normalize_module_names(body.money_visible_related_modules)
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO finance_settings (key, value, updated_at)
            VALUES (%s, %s::jsonb, NOW())
            ON CONFLICT (key)
            DO UPDATE SET value=EXCLUDED.value, updated_at=NOW()
            """,
            ("money_visible_related_modules", json.dumps(normalized, ensure_ascii=False)),
        )
    return FinanceSettingsOut(money_visible_related_modules=normalized)


@app.put("/finance/price-rules/{work_type_uuid}", response_model=PriceRuleOut)
def upsert_price_rule(work_type_uuid: uuid.UUID, body: PriceRuleIn) -> PriceRuleOut:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO price_rules (work_type_uuid, amount, currency, updated_at)
            VALUES (%s, %s, %s, NOW())
            ON CONFLICT (work_type_uuid)
            DO UPDATE SET amount=EXCLUDED.amount, currency=EXCLUDED.currency, updated_at=NOW()
            RETURNING work_type_uuid, amount, currency, updated_at
            """,
            (work_type_uuid, body.amount, body.currency.strip()),
        )
        row = cur.fetchone()
    return PriceRuleOut(
        work_type_uuid=row[0],
        amount=float(row[1]),
        currency=row[2],
        updated_at=row[3],
    )


@app.get("/finance/price-rules/{work_type_uuid}", response_model=PriceRuleOut)
def get_price_rule(work_type_uuid: uuid.UUID) -> PriceRuleOut:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT work_type_uuid, amount, currency, updated_at FROM price_rules WHERE work_type_uuid=%s",
            (work_type_uuid,),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="price rule not found")
    return PriceRuleOut(
        work_type_uuid=row[0],
        amount=float(row[1]),
        currency=row[2],
        updated_at=row[3],
    )


@app.put("/finance/order-lines", response_model=OrderFinanceLineOut)
def upsert_order_line(body: OrderFinanceLineIn, request: Request) -> OrderFinanceLineOut:
    amount = body.amount
    prepayment = body.prepayment
    cost_price = body.cost_price
    currency = body.currency.strip() if body.currency else None
    payment_method = body.payment_method
    is_paid = bool(body.is_paid) if body.is_paid is not None else False
    source = "manual"
    changed_by_uuid = str(request.headers.get("x-user-uuid", "")).strip() or None
    changed_by_name = _resolve_user_name(changed_by_uuid)
    with db() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT amount, prepayment, cost_price, is_paid, payment_method
            FROM order_finance_lines
            WHERE order_uuid=%s AND work_type_uuid=%s
            """,
            (body.order_uuid, body.work_type_uuid),
        )
        previous = cur.fetchone()
        if amount is None:
            cur.execute(
                "SELECT amount, currency FROM price_rules WHERE work_type_uuid=%s",
                (body.work_type_uuid,),
            )
            rule = cur.fetchone()
            if not rule:
                raise HTTPException(
                    status_code=400,
                    detail="price rule not found for work_type_uuid, pass amount manually or create rule first",
                )
            amount = float(rule[0])
            if not currency:
                currency = rule[1]
            source = "rule"
        if currency is None:
            currency = "RUB"

        cur.execute(
            """
            INSERT INTO order_finance_lines (id, order_uuid, work_type_uuid, amount, prepayment, cost_price, currency, payment_method, is_paid, source, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (order_uuid, work_type_uuid)
            DO UPDATE SET amount=EXCLUDED.amount, prepayment=EXCLUDED.prepayment, cost_price=EXCLUDED.cost_price, currency=EXCLUDED.currency, payment_method=EXCLUDED.payment_method, is_paid=EXCLUDED.is_paid, source=EXCLUDED.source, updated_at=NOW()
            RETURNING id, order_uuid, work_type_uuid, amount, prepayment, cost_price, currency, payment_method, is_paid, source, updated_at
            """,
            (uuid.uuid4(), body.order_uuid, body.work_type_uuid, amount, prepayment, cost_price, currency, payment_method, is_paid, source),
        )
        row = cur.fetchone()
        old_amount = float(previous[0]) if previous and previous[0] is not None else None
        old_prepayment = float(previous[1]) if previous and previous[1] is not None else None
        old_cost_price = float(previous[2]) if previous and previous[2] is not None else None
        old_is_paid = bool(previous[3]) if previous and previous[3] is not None else None
        old_payment_method = str(previous[4]) if previous and previous[4] is not None else None
        new_amount = float(row[3])
        new_prepayment = float(row[4]) if row[4] is not None else None
        new_cost_price = float(row[5]) if row[5] is not None else None
        new_is_paid = bool(row[8])
        new_payment_method = str(row[7]) if row[7] is not None else None
        changed = (
            previous is None
            or old_amount != new_amount
            or old_prepayment != new_prepayment
            or old_cost_price != new_cost_price
            or old_is_paid != new_is_paid
            or old_payment_method != new_payment_method
        )
        if changed:
            history_id = uuid.uuid4()
            cur.execute(
                """
                INSERT INTO order_finance_line_history (
                  id, order_uuid, work_type_uuid,
                  old_amount, new_amount,
                  old_prepayment, new_prepayment,
                  old_cost_price, new_cost_price,
                  old_is_paid, new_is_paid,
                  old_payment_method, new_payment_method,
                  changed_by_uuid, changed_by_name, changed_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                RETURNING changed_at
                """,
                (
                    history_id,
                    body.order_uuid,
                    body.work_type_uuid,
                    old_amount,
                    new_amount,
                    old_prepayment,
                    new_prepayment,
                    old_cost_price,
                    new_cost_price,
                    old_is_paid,
                    new_is_paid,
                    old_payment_method,
                    new_payment_method,
                    changed_by_uuid,
                    changed_by_name,
                ),
            )
            changed_at = cur.fetchone()[0]
            old_received = _received_amount(old_is_paid, old_amount, old_prepayment)
            new_received = _received_amount(new_is_paid, new_amount, new_prepayment)
            delta = new_received - old_received
            if delta != 0:
                entry_kind = _payment_entry_kind(
                    old_is_paid,
                    new_is_paid,
                    delta,
                    body.payment_event,
                )
                cur.execute(
                    """
                    INSERT INTO order_payment_ledger_entries (
                      id, order_uuid, work_type_uuid, finance_history_id,
                      delta_amount, entry_kind, occurred_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        uuid.uuid4(),
                        body.order_uuid,
                        body.work_type_uuid,
                        history_id,
                        delta,
                        entry_kind,
                        changed_at,
                    ),
                )
    return OrderFinanceLineOut(
        id=row[0],
        order_uuid=row[1],
        work_type_uuid=row[2],
        amount=float(row[3]),
        prepayment=float(row[4]) if row[4] is not None else None,
        cost_price=float(row[5]) if row[5] is not None else None,
        currency=row[6],
        payment_method=row[7],
        is_paid=bool(row[8]),
        source=row[9],
        updated_at=row[10],
    )


@app.get("/finance/orders/{order_uuid}/history", response_model=list[FinanceLineHistoryOut])
def list_order_history(order_uuid: uuid.UUID, limit: int = 100) -> list[FinanceLineHistoryOut]:
    safe_limit = max(1, min(int(limit), 500))
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT
              id, order_uuid, work_type_uuid,
              old_amount, new_amount,
              old_prepayment, new_prepayment,
              old_cost_price, new_cost_price,
              old_is_paid, new_is_paid,
              old_payment_method, new_payment_method,
              changed_by_uuid, changed_by_name, changed_at
            FROM order_finance_line_history
            WHERE order_uuid=%s
            ORDER BY changed_at DESC
            LIMIT %s
            """,
            (order_uuid, safe_limit),
        )
        rows = cur.fetchall()
    return [
        FinanceLineHistoryOut(
            id=row[0],
            order_uuid=row[1],
            work_type_uuid=row[2],
            old_amount=float(row[3]) if row[3] is not None else None,
            new_amount=float(row[4]) if row[4] is not None else None,
            old_prepayment=float(row[5]) if row[5] is not None else None,
            new_prepayment=float(row[6]) if row[6] is not None else None,
            old_cost_price=float(row[7]) if row[7] is not None else None,
            new_cost_price=float(row[8]) if row[8] is not None else None,
            old_is_paid=bool(row[9]) if row[9] is not None else None,
            new_is_paid=bool(row[10]) if row[10] is not None else None,
            old_payment_method=row[11],
            new_payment_method=row[12],
            changed_by_uuid=row[13],
            changed_by_name=row[14] or "",
            changed_at=row[15],
        )
        for row in rows
    ]


@app.get("/finance/orders/changed-by-date", response_model=list[FinanceChangedOrderOut])
def list_orders_changed_by_date(changed_from: str, changed_to: str) -> list[FinanceChangedOrderOut]:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT h.order_uuid, MAX(h.changed_at) AS changed_at
            FROM order_finance_line_history h
            JOIN order_finance_lines l
              ON l.order_uuid = h.order_uuid
             AND l.work_type_uuid = h.work_type_uuid
            WHERE h.changed_at >= (%s::date::timestamp AT TIME ZONE %s)
              AND h.changed_at < ((%s::date::timestamp + INTERVAL '1 day') AT TIME ZONE %s)
              AND COALESCE(h.new_amount, h.old_amount) IS NOT NULL
              AND h.new_is_paid = TRUE
              AND l.is_paid = TRUE
            GROUP BY h.order_uuid
            ORDER BY MAX(h.changed_at) DESC
            """,
            (changed_from, BUSINESS_TIMEZONE, changed_to, BUSINESS_TIMEZONE),
        )
        rows = cur.fetchall()
    return [FinanceChangedOrderOut(order_uuid=row[0], changed_at=row[1]) for row in rows]


@app.post("/finance/revenue-summary", response_model=RevenueSummaryOut)
def revenue_summary(body: RevenueSummaryIn) -> RevenueSummaryOut:
    order_uuids = [str(x) for x in (body.order_uuids or [])]
    if not order_uuids:
        return RevenueSummaryOut(total_received=0, total_cost_price=0, orders_with_finance=0)
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT
              COALESCE(SUM(CASE WHEN is_paid THEN amount ELSE COALESCE(prepayment, 0) END), 0),
              COALESCE(SUM(COALESCE(cost_price, 0)), 0),
              COUNT(DISTINCT order_uuid)
            FROM order_finance_lines
            WHERE order_uuid = ANY(%s::uuid[])
            """,
            (order_uuids,),
        )
        row = cur.fetchone()
    return RevenueSummaryOut(
        total_received=float(row[0] or 0),
        total_cost_price=float(row[1] or 0),
        orders_with_finance=int(row[2] or 0),
    )


@app.get("/finance/payment-ledger/by-date", response_model=list[PaymentLedgerEntryOut])
def list_payment_ledger_by_date(
    occurred_from: str, occurred_to: str, include_reported: bool = False
) -> list[PaymentLedgerEntryOut]:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, order_uuid, work_type_uuid, delta_amount, entry_kind, occurred_at, report_id
            FROM order_payment_ledger_entries
            WHERE occurred_at >= (%s::date::timestamp AT TIME ZONE %s)
              AND occurred_at < ((%s::date::timestamp + INTERVAL '1 day') AT TIME ZONE %s)
              AND (%s OR report_id IS NULL)
            ORDER BY occurred_at ASC, id ASC
            """,
            (occurred_from, BUSINESS_TIMEZONE, occurred_to, BUSINESS_TIMEZONE, include_reported),
        )
        rows = cur.fetchall()
    return [
        PaymentLedgerEntryOut(
            id=row[0],
            order_uuid=row[1],
            work_type_uuid=row[2],
            delta_amount=float(row[3]),
            entry_kind=str(row[4]),
            occurred_at=row[5],
            report_id=row[6],
        )
        for row in rows
    ]


@app.post("/finance/payment-ledger/assign-to-report", response_model=PaymentLedgerAssignOut)
def assign_payment_ledger_to_report(body: PaymentLedgerAssignIn) -> PaymentLedgerAssignOut:
    entry_ids = [entry.ledger_entry_id for entry in body.entries]
    if len(entry_ids) != len(set(entry_ids)):
        raise HTTPException(status_code=400, detail="payment ledger entry ids must be unique")
    expected = {item.order_uuid: Decimal(str(item.amount)) for item in body.expected_totals}
    if len(expected) != len(body.expected_totals):
        raise HTTPException(status_code=400, detail="expected order totals must be unique")
    if not entry_ids:
        if any(amount != 0 for amount in expected.values()):
            raise HTTPException(status_code=409, detail="paid revenue has no payment ledger entries")
        return PaymentLedgerAssignOut(assigned_count=0)

    with db() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, order_uuid, delta_amount, report_id
            FROM order_payment_ledger_entries
            WHERE id = ANY(%s::uuid[])
            FOR UPDATE
            """,
            ([str(item) for item in entry_ids],),
        )
        rows = cur.fetchall()
        if len(rows) != len(entry_ids):
            raise HTTPException(status_code=409, detail="payment ledger entry not found")
        entry_order_by_id = {entry.ledger_entry_id: entry.order_uuid for entry in body.entries}
        actual: dict[uuid.UUID, Decimal] = {}
        for entry_id, order_uuid, amount, assigned_report_id in rows:
            if entry_order_by_id.get(entry_id) != order_uuid:
                raise HTTPException(status_code=409, detail="payment ledger entry belongs to another order")
            if assigned_report_id not in {None, body.report_id}:
                raise HTTPException(status_code=409, detail="payment ledger entry is already reported")
            actual[order_uuid] = actual.get(order_uuid, Decimal("0")) + Decimal(amount)
        if set(actual) != set(expected):
            raise HTTPException(status_code=409, detail="payment ledger orders do not match report rows")
        if any(abs(actual[order_id] - expected[order_id]) > Decimal("0.005") for order_id in actual):
            raise HTTPException(status_code=409, detail="paid revenue does not match payment ledger")
        cur.execute(
            """
            UPDATE order_payment_ledger_entries
            SET report_id=%s, reported_at=NOW()
            WHERE id = ANY(%s::uuid[]) AND (report_id IS NULL OR report_id=%s)
            """,
            (body.report_id, [str(item) for item in entry_ids], body.report_id),
        )
        if cur.rowcount != len(entry_ids):
            raise HTTPException(status_code=409, detail="payment ledger entries could not be assigned")
    return PaymentLedgerAssignOut(assigned_count=len(entry_ids))


@app.post("/finance/payment-ledger/release-report/{report_id}", response_model=PaymentLedgerAssignOut)
def release_payment_ledger_report(report_id: uuid.UUID) -> PaymentLedgerAssignOut:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_payment_ledger_entries
            SET report_id=NULL, reported_at=NULL
            WHERE report_id=%s
            """,
            (report_id,),
        )
        released_count = cur.rowcount
    return PaymentLedgerAssignOut(assigned_count=released_count)


@app.get("/finance/orders/statuses", response_model=list[OrderFinanceStatusOut])
def list_order_statuses(order_ids: str) -> list[OrderFinanceStatusOut]:
    parsed_ids = [uuid.UUID(part.strip()) for part in order_ids.split(",") if part.strip()]
    parsed_ids = list(dict.fromkeys(parsed_ids))[:500]
    if not parsed_ids:
        return []
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT order_uuid, COUNT(*)::int AS line_count, BOOL_AND(is_paid) AS is_paid, COALESCE(SUM(amount), 0) AS total_amount
            FROM order_finance_lines
            WHERE order_uuid = ANY(%s::uuid[])
            GROUP BY order_uuid
            """,
            ([str(item) for item in parsed_ids],),
        )
        rows = {row[0]: (int(row[1] or 0), bool(row[2]), float(row[3] or 0)) for row in cur.fetchall()}
    result = []
    for order_id in parsed_ids:
        line_count, is_paid, total_amount = rows.get(order_id, (0, False, 0.0))
        can_issue = total_amount <= 0 or is_paid
        result.append(
            OrderFinanceStatusOut(
                order_uuid=order_id,
                has_lines=line_count > 0,
                is_paid=is_paid,
                total_amount=total_amount,
                can_issue=can_issue,
            )
        )
    return result


@app.get("/finance/orders/{order_uuid}/lines", response_model=list[OrderFinanceLineOut])
def list_order_lines(order_uuid: uuid.UUID) -> list[OrderFinanceLineOut]:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, order_uuid, work_type_uuid, amount, prepayment, cost_price, currency, payment_method, is_paid, source, updated_at
            FROM order_finance_lines
            WHERE order_uuid=%s
            ORDER BY updated_at DESC
            """,
            (order_uuid,),
        )
        rows = cur.fetchall()
    return [
        OrderFinanceLineOut(
            id=row[0],
            order_uuid=row[1],
            work_type_uuid=row[2],
            amount=float(row[3]),
            prepayment=float(row[4]) if row[4] is not None else None,
            cost_price=float(row[5]) if row[5] is not None else None,
            currency=row[6],
            payment_method=row[7],
            is_paid=bool(row[8]),
            source=row[9],
            updated_at=row[10],
        )
        for row in rows
    ]


@app.put("/finance/buyback-lines", response_model=BuybackFinanceLineOut)
def upsert_buyback_line(body: BuybackFinanceLineIn, request: Request) -> BuybackFinanceLineOut:
    changed_by_uuid = str(request.headers.get("x-user-uuid", "")).strip() or None
    changed_by_name = _resolve_user_name(changed_by_uuid)
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT amount, payment_method
            FROM buyback_finance_lines
            WHERE deal_uuid=%s
            """,
            (body.deal_uuid,),
        )
        previous = cur.fetchone()
        cur.execute(
            """
            INSERT INTO buyback_finance_lines (id, deal_uuid, amount, currency, payment_method, updated_at)
            VALUES (%s, %s, %s, %s, %s, NOW())
            ON CONFLICT (deal_uuid)
            DO UPDATE SET amount=EXCLUDED.amount, currency=EXCLUDED.currency, payment_method=EXCLUDED.payment_method, updated_at=NOW()
            RETURNING id, deal_uuid, amount, currency, payment_method, updated_at
            """,
            (uuid.uuid4(), body.deal_uuid, body.amount, body.currency.strip(), body.payment_method),
        )
        row = cur.fetchone()
        old_amount = float(previous[0]) if previous and previous[0] is not None else None
        old_payment_method = str(previous[1]) if previous and previous[1] is not None else None
        new_amount = float(row[2])
        new_payment_method = str(row[4])
        changed = previous is None or old_amount != new_amount or old_payment_method != new_payment_method
        if changed:
            cur.execute(
                """
                INSERT INTO buyback_finance_line_history (
                  id, deal_uuid,
                  old_amount, new_amount,
                  old_payment_method, new_payment_method,
                  changed_by_uuid, changed_by_name, changed_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                """,
                (
                    uuid.uuid4(),
                    body.deal_uuid,
                    old_amount,
                    new_amount,
                    old_payment_method,
                    new_payment_method,
                    changed_by_uuid,
                    changed_by_name,
                ),
            )
    return BuybackFinanceLineOut(
        id=row[0],
        deal_uuid=row[1],
        amount=float(row[2]),
        currency=row[3],
        payment_method=row[4],
        updated_at=row[5],
    )


@app.get("/finance/buyback-lines", response_model=list[BuybackFinanceLineOut])
def list_buyback_lines(limit: int = 500) -> list[BuybackFinanceLineOut]:
    safe_limit = max(1, min(int(limit), 2000))
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, deal_uuid, amount, currency, payment_method, updated_at
            FROM buyback_finance_lines
            ORDER BY updated_at DESC
            LIMIT %s
            """,
            (safe_limit,),
        )
        rows = cur.fetchall()
    return [
        BuybackFinanceLineOut(
            id=row[0],
            deal_uuid=row[1],
            amount=float(row[2]),
            currency=row[3],
            payment_method=row[4],
            updated_at=row[5],
        )
        for row in rows
    ]


@app.get("/finance/buyback-lines/{deal_uuid}/history", response_model=list[BuybackFinanceHistoryOut])
def list_buyback_history(deal_uuid: uuid.UUID, limit: int = 100) -> list[BuybackFinanceHistoryOut]:
    safe_limit = max(1, min(int(limit), 500))
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT
              id, deal_uuid,
              old_amount, new_amount,
              old_payment_method, new_payment_method,
              changed_by_uuid, changed_by_name, changed_at
            FROM buyback_finance_line_history
            WHERE deal_uuid=%s
            ORDER BY changed_at DESC
            LIMIT %s
            """,
            (deal_uuid, safe_limit),
        )
        rows = cur.fetchall()
    return [
        BuybackFinanceHistoryOut(
            id=row[0],
            deal_uuid=row[1],
            old_amount=float(row[2]) if row[2] is not None else None,
            new_amount=float(row[3]) if row[3] is not None else None,
            old_payment_method=row[4],
            new_payment_method=row[5],
            changed_by_uuid=row[6],
            changed_by_name=row[7] or "",
            changed_at=row[8],
        )
        for row in rows
    ]


_BUYBACK_SALE_COLUMNS = (
    "id, deal_uuid, deal_number, deal_title, sale_amount, cost_amount, currency, payment_method, "
    "warehouse_id, sold_by_uuid, sold_by_name, sold_at, report_id"
)


def _buyback_sale_from_row(row) -> BuybackSaleOut:
    return BuybackSaleOut(
        id=row[0],
        deal_uuid=row[1],
        deal_number=row[2],
        deal_title=row[3] or "",
        sale_amount=float(row[4]),
        cost_amount=float(row[5] or 0),
        currency=row[6],
        payment_method=row[7],
        warehouse_id=row[8],
        sold_by_uuid=row[9],
        sold_by_name=row[10] or "",
        sold_at=row[11],
        report_id=row[12],
    )


@app.post("/finance/buyback-sales", response_model=BuybackSaleOut, status_code=201)
def create_buyback_sale(body: BuybackSaleIn, request: Request) -> BuybackSaleOut:
    sold_by_uuid = str(request.headers.get("x-user-uuid", "")).strip() or None
    sold_by_name = _resolve_user_name(sold_by_uuid)
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM buyback_sales WHERE deal_uuid=%s", (body.deal_uuid,))
        if cur.fetchone():
            raise HTTPException(status_code=409, detail="sale for this deal already exists")
        cur.execute(
            f"""
            INSERT INTO buyback_sales (
              id, deal_uuid, deal_number, deal_title, sale_amount, cost_amount, currency,
              payment_method, warehouse_id, sold_by_uuid, sold_by_name, sold_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING {_BUYBACK_SALE_COLUMNS}
            """,
            (
                uuid.uuid4(),
                body.deal_uuid,
                body.deal_number,
                body.deal_title.strip(),
                body.sale_amount,
                body.cost_amount,
                body.currency.strip(),
                body.payment_method,
                body.warehouse_id,
                sold_by_uuid,
                sold_by_name,
            ),
        )
        row = cur.fetchone()
    return _buyback_sale_from_row(row)


@app.get("/finance/buyback-sales", response_model=list[BuybackSaleOut])
def list_buyback_sales(
    warehouse_id: uuid.UUID | None = None,
    report_id: uuid.UUID | None = None,
    unreported: bool = False,
    sold_date: str | None = None,
    limit: int = 500,
) -> list[BuybackSaleOut]:
    safe_limit = max(1, min(int(limit), 2000))
    where_parts: list[str] = []
    params: list = []
    if warehouse_id:
        where_parts.append("warehouse_id = %s")
        params.append(warehouse_id)
    if report_id:
        where_parts.append("report_id = %s")
        params.append(report_id)
    if unreported:
        where_parts.append("report_id IS NULL")
    if sold_date:
        where_parts.append("sold_at >= (%s::date::timestamp AT TIME ZONE %s)")
        where_parts.append("sold_at < ((%s::date::timestamp + INTERVAL '1 day') AT TIME ZONE %s)")
        params.extend([sold_date, BUSINESS_TIMEZONE, sold_date, BUSINESS_TIMEZONE])
    where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
    params.append(safe_limit)
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT {_BUYBACK_SALE_COLUMNS} FROM buyback_sales {where_sql} ORDER BY sold_at DESC LIMIT %s",
            tuple(params),
        )
        rows = cur.fetchall()
    return [_buyback_sale_from_row(row) for row in rows]


@app.post("/finance/buyback-sales/assign-to-report", response_model=BuybackSaleAssignOut)
def assign_buyback_sales_to_report(body: BuybackSaleAssignIn) -> BuybackSaleAssignOut:
    sale_ids = list(dict.fromkeys(body.sale_ids))
    if len(sale_ids) != len(body.sale_ids):
        raise HTTPException(status_code=400, detail="buyback sale ids must be unique")
    if not sale_ids:
        if abs(body.expected_total) > 0.005:
            raise HTTPException(status_code=409, detail="buyback income has no sales")
        return BuybackSaleAssignOut(assigned_count=0)
    with db() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, sale_amount, warehouse_id, report_id
            FROM buyback_sales
            WHERE id = ANY(%s::uuid[])
            FOR UPDATE
            """,
            ([str(item) for item in sale_ids],),
        )
        rows = cur.fetchall()
        if len(rows) != len(sale_ids):
            raise HTTPException(status_code=409, detail="buyback sale not found")
        total = Decimal("0")
        for row in rows:
            if row[3] is not None:
                raise HTTPException(status_code=409, detail="buyback sale already included in report")
            if row[2] != body.warehouse_id:
                raise HTTPException(status_code=409, detail="buyback sale belongs to another warehouse")
            total += Decimal(str(row[1]))
        if abs(total - Decimal(str(body.expected_total))) > Decimal("0.005"):
            raise HTTPException(status_code=409, detail="buyback income changed, reload the page")
        cur.execute(
            """
            UPDATE buyback_sales
            SET report_id=%s, reported_at=NOW()
            WHERE id = ANY(%s::uuid[]) AND report_id IS NULL
            """,
            (body.report_id, [str(item) for item in sale_ids]),
        )
        if cur.rowcount != len(sale_ids):
            raise HTTPException(status_code=409, detail="buyback sales could not be assigned")
    return BuybackSaleAssignOut(assigned_count=len(sale_ids))


@app.post("/finance/buyback-sales/release-report/{report_id}", response_model=BuybackSaleAssignOut)
def release_buyback_sales_report(report_id: uuid.UUID) -> BuybackSaleAssignOut:
    with db() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE buyback_sales SET report_id=NULL, reported_at=NULL WHERE report_id=%s",
            (report_id,),
        )
        released = cur.rowcount
    return BuybackSaleAssignOut(assigned_count=released)


def _keycloak_admin_token() -> str:
    data = urlencode(
        {
            "client_id": "admin-cli",
            "grant_type": "password",
            "username": KEYCLOAK_ADMIN_USER,
            "password": KEYCLOAK_ADMIN_PASSWORD,
        }
    ).encode()
    req = UrlRequest(
        f"{KEYCLOAK_INTERNAL_URL}/realms/master/protocol/openid-connect/token",
        data=data,
        headers={"content-type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        payload = resp.read().decode("utf-8")
    token = str(json.loads(payload or "{}").get("access_token") or "")
    if not token:
        return ""
    return token


def _resolve_user_name(user_uuid: str | None) -> str:
    if not user_uuid:
        return ""
    try:
        token = _keycloak_admin_token()
        if not token:
            return ""
        req = UrlRequest(
            f"{KEYCLOAK_INTERNAL_URL}/admin/realms/{KEYCLOAK_REALM}/users/{user_uuid}",
            headers={"authorization": f"Bearer {token}"},
            method="GET",
        )
        with urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8") or "{}")
        first = str(payload.get("firstName") or "").strip()
        last = str(payload.get("lastName") or "").strip()
        full_name = (f"{first} {last}").strip()
        if full_name:
            return full_name
        username = str(payload.get("username") or "").strip()
        if username:
            return username
        return str(payload.get("email") or "").strip()
    except Exception:
        return ""
