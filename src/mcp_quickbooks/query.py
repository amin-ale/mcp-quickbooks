from __future__ import annotations

from typing import Any

ENTITY_NAMES = {"invoice": "Invoice", "customer": "Customer", "payment": "Payment"}


def escape_literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _clause(field: str, op: str, value: str) -> str:
    return f"{field} {op} '{escape_literal(value)}'"


def build_query(
    entity: str,
    *,
    conditions: list[str] | None = None,
    order_by: str | None = None,
    start_position: int = 1,
    max_results: int = 20,
) -> str:
    name = ENTITY_NAMES[entity]
    parts = [f"SELECT * FROM {name}"]
    if conditions:
        parts.append("WHERE " + " AND ".join(conditions))
    if order_by:
        parts.append(f"ORDERBY {order_by}")
    parts.append(f"STARTPOSITION {max(1, start_position)}")
    parts.append(f"MAXRESULTS {max(1, min(max_results, 1000))}")
    return " ".join(parts)


def customer_conditions(
    *,
    name_contains: str | None = None,
    email: str | None = None,
    active: bool | None = None,
) -> list[str]:
    conditions: list[str] = []
    if name_contains:
        conditions.append(f"DisplayName LIKE '{escape_literal(name_contains)}%'")
    if email:
        conditions.append(_clause("PrimaryEmailAddr", "=", email))
    if active is not None:
        conditions.append(f"Active = {'true' if active else 'false'}")
    return conditions


def invoice_conditions(
    *,
    customer_id: str | None = None,
    min_date: str | None = None,
    max_date: str | None = None,
    doc_number: str | None = None,
) -> list[str]:
    conditions: list[str] = []
    if customer_id:
        conditions.append(_clause("CustomerRef", "=", customer_id))
    if min_date:
        conditions.append(_clause("TxnDate", ">=", min_date))
    if max_date:
        conditions.append(_clause("TxnDate", "<=", max_date))
    if doc_number:
        conditions.append(_clause("DocNumber", "=", doc_number))
    return conditions


def payment_conditions(
    *,
    customer_id: str | None = None,
    min_date: str | None = None,
    max_date: str | None = None,
) -> list[str]:
    conditions: list[str] = []
    if customer_id:
        conditions.append(_clause("CustomerRef", "=", customer_id))
    if min_date:
        conditions.append(_clause("TxnDate", ">=", min_date))
    if max_date:
        conditions.append(_clause("TxnDate", "<=", max_date))
    return conditions


def extract_items(query_response: dict[str, Any], entity: str) -> list[dict[str, Any]]:
    return query_response.get(ENTITY_NAMES[entity], [])
