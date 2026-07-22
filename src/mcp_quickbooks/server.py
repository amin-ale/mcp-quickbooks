from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from .auth import AuthManager
from .client import QBOClient
from .config import Settings, load_settings
from .errors import QBOError
from .models import CustomerInput, InvoiceInput, PaymentInput
from . import query as q

INSTRUCTIONS = (
    "Read and write QuickBooks Online accounting data (invoices, customers, payments) "
    "for the connected sandbox or production company. Reads are safe; create/update/delete "
    "tools mutate the company file. Always confirm the SyncToken from a fresh read before "
    "updating or deleting a transaction."
)


def _ok(entity: str, value: Any) -> dict[str, Any]:
    return {"ok": True, entity: value}


def _err(exc: QBOError) -> dict[str, Any]:
    return exc.to_response()


class ServerContext:
    def __init__(self, settings: Settings, client: QBOClient) -> None:
        self.settings = settings
        self.client = client


def build_server(settings: Settings | None = None, client: QBOClient | None = None) -> FastMCP:
    settings = settings or load_settings()
    if client is None:
        auth = AuthManager(settings)
        client = QBOClient(settings, auth)

    mcp = FastMCP(
        name="quickbooks",
        instructions=INSTRUCTIONS,
        host=settings.http_host,
        port=settings.http_port,
        json_response=settings.http_json_response,
    )

    @mcp.tool(description="Create a customer in QuickBooks Online. DisplayName must be unique.")
    async def create_customer(customer: CustomerInput) -> dict[str, Any]:
        try:
            return _ok("customer", await client.create("customer", customer.to_qbo()))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(description="Fetch a single customer by its QuickBooks Id.")
    async def get_customer(customer_id: str) -> dict[str, Any]:
        try:
            return _ok("customer", await client.read("customer", customer_id))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        description=(
            "Update a customer. Provide the Id and the current SyncToken (from a fresh get_customer) "
            "plus the fields to change. This is a sparse update; omitted fields are left unchanged."
        )
    )
    async def update_customer(customer_id: str, sync_token: str, customer: CustomerInput) -> dict[str, Any]:
        payload = customer.to_qbo()
        payload["Id"] = customer_id
        payload["SyncToken"] = sync_token
        try:
            return _ok("customer", await client.update("customer", payload))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        description=(
            "Deactivate a customer. QuickBooks Online has no hard delete for customers, so this sets "
            "Active to false, hiding the customer while preserving history. Requires the current SyncToken."
        )
    )
    async def delete_customer(customer_id: str, sync_token: str) -> dict[str, Any]:
        payload = {"Id": customer_id, "SyncToken": sync_token, "Active": False}
        try:
            return _ok("customer", await client.update("customer", payload))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(description="List customers, most-recently-updated first. Supports pagination.")
    async def list_customers(start_position: int = 1, max_results: int = 20) -> dict[str, Any]:
        statement = q.build_query(
            "customer",
            order_by="MetaData.LastUpdatedTime DESC",
            start_position=start_position,
            max_results=max_results,
        )
        return await _run_list("customer", "customers", statement)

    @mcp.tool(
        description=(
            "Search customers by partial display name (prefix match), exact email, and/or active flag. "
            "At least one filter is recommended."
        )
    )
    async def search_customers(
        name_contains: str | None = None,
        email: str | None = None,
        active: bool | None = None,
        start_position: int = 1,
        max_results: int = 20,
    ) -> dict[str, Any]:
        conditions = q.customer_conditions(name_contains=name_contains, email=email, active=active)
        statement = q.build_query(
            "customer", conditions=conditions, start_position=start_position, max_results=max_results
        )
        return await _run_list("customer", "customers", statement)

    @mcp.tool(description="Create an invoice for a customer with one or more line items.")
    async def create_invoice(invoice: InvoiceInput) -> dict[str, Any]:
        try:
            return _ok("invoice", await client.create("invoice", invoice.to_qbo()))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(description="Fetch a single invoice by its QuickBooks Id.")
    async def get_invoice(invoice_id: str) -> dict[str, Any]:
        try:
            return _ok("invoice", await client.read("invoice", invoice_id))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        description=(
            "Update an invoice. Provide the Id, current SyncToken, and the new full set of fields. "
            "Invoice lines are replaced wholesale, so include every line the invoice should end with."
        )
    )
    async def update_invoice(invoice_id: str, sync_token: str, invoice: InvoiceInput) -> dict[str, Any]:
        payload = invoice.to_qbo()
        payload["Id"] = invoice_id
        payload["SyncToken"] = sync_token
        try:
            return _ok("invoice", await client.update("invoice", payload, sparse=False))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(description="Delete an invoice permanently. Requires the current SyncToken.")
    async def delete_invoice(invoice_id: str, sync_token: str) -> dict[str, Any]:
        try:
            return _ok("invoice", await client.delete("invoice", invoice_id, sync_token))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(description="List invoices, most-recent transaction date first. Supports pagination.")
    async def list_invoices(start_position: int = 1, max_results: int = 20) -> dict[str, Any]:
        statement = q.build_query(
            "invoice", order_by="TxnDate DESC", start_position=start_position, max_results=max_results
        )
        return await _run_list("invoice", "invoices", statement)

    @mcp.tool(
        description=(
            "Search invoices by customer Id, transaction date range (YYYY-MM-DD), and/or document number."
        )
    )
    async def search_invoices(
        customer_id: str | None = None,
        min_date: str | None = None,
        max_date: str | None = None,
        doc_number: str | None = None,
        start_position: int = 1,
        max_results: int = 20,
    ) -> dict[str, Any]:
        conditions = q.invoice_conditions(
            customer_id=customer_id, min_date=min_date, max_date=max_date, doc_number=doc_number
        )
        statement = q.build_query(
            "invoice", conditions=conditions, start_position=start_position, max_results=max_results
        )
        return await _run_list("invoice", "invoices", statement)

    @mcp.tool(description="Record a payment received from a customer, optionally applied to an invoice.")
    async def create_payment(payment: PaymentInput) -> dict[str, Any]:
        try:
            return _ok("payment", await client.create("payment", payment.to_qbo()))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(description="Fetch a single payment by its QuickBooks Id.")
    async def get_payment(payment_id: str) -> dict[str, Any]:
        try:
            return _ok("payment", await client.read("payment", payment_id))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        description=(
            "Update a payment. Provide the Id, current SyncToken, and the payment fields. "
            "Amounts and linked transactions are replaced with the values supplied."
        )
    )
    async def update_payment(payment_id: str, sync_token: str, payment: PaymentInput) -> dict[str, Any]:
        payload = payment.to_qbo()
        payload["Id"] = payment_id
        payload["SyncToken"] = sync_token
        try:
            return _ok("payment", await client.update("payment", payload, sparse=False))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(description="Delete a payment permanently. Requires the current SyncToken.")
    async def delete_payment(payment_id: str, sync_token: str) -> dict[str, Any]:
        try:
            return _ok("payment", await client.delete("payment", payment_id, sync_token))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(description="List payments, most-recent transaction date first. Supports pagination.")
    async def list_payments(start_position: int = 1, max_results: int = 20) -> dict[str, Any]:
        statement = q.build_query(
            "payment", order_by="TxnDate DESC", start_position=start_position, max_results=max_results
        )
        return await _run_list("payment", "payments", statement)

    @mcp.tool(description="Search payments by customer Id and/or transaction date range (YYYY-MM-DD).")
    async def search_payments(
        customer_id: str | None = None,
        min_date: str | None = None,
        max_date: str | None = None,
        start_position: int = 1,
        max_results: int = 20,
    ) -> dict[str, Any]:
        conditions = q.payment_conditions(customer_id=customer_id, min_date=min_date, max_date=max_date)
        statement = q.build_query(
            "payment", conditions=conditions, start_position=start_position, max_results=max_results
        )
        return await _run_list("payment", "payments", statement)

    async def _collect_all(
        entity: str,
        *,
        conditions: list[str] | None = None,
        order_by: str | None = None,
        page_size: int = 1000,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        start_position = 1
        while True:
            statement = q.build_query(
                entity,
                conditions=conditions,
                order_by=order_by,
                start_position=start_position,
                max_results=page_size,
            )
            response = await client.query(statement)
            page = q.extract_items(response, entity)
            items.extend(page)
            if len(page) < page_size:
                return items
            start_position += page_size

    async def _run_list(entity: str, plural: str, statement: str) -> dict[str, Any]:
        try:
            response = await client.query(statement)
            items = q.extract_items(response, entity)
            return {
                "ok": True,
                "count": len(items),
                plural: items,
                "start_position": response.get("startPosition"),
                "max_results": response.get("maxResults"),
            }
        except QBOError as exc:
            return _err(exc)

    @mcp.resource(
        "qbo://company",
        name="company-profile",
        description="Company profile and legal address for the connected QuickBooks Online realm.",
        mime_type="application/json",
    )
    async def company_resource() -> str:
        try:
            info = await client.company_info()
            summary = {
                "company_name": info.get("CompanyName"),
                "legal_name": info.get("LegalName"),
                "country": info.get("Country"),
                "email": (info.get("Email") or {}).get("Address"),
                "fiscal_year_start_month": info.get("FiscalYearStartMonth"),
            }
            return json.dumps(summary, indent=2)
        except QBOError as exc:
            return json.dumps(_err(exc), indent=2)

    @mcp.resource(
        "qbo://summary/receivables",
        name="receivables-summary",
        description="Accounts-receivable summary: open invoice count and outstanding balance by status.",
        mime_type="application/json",
    )
    async def receivables_resource() -> str:
        try:
            invoices = await _collect_all("invoice", order_by="TxnDate DESC")
            open_invoices = [i for i in invoices if float(i.get("Balance", 0) or 0) > 0]
            outstanding = sum(float(i.get("Balance", 0) or 0) for i in open_invoices)
            overdue = [i for i in open_invoices if i.get("DueDate") and _is_overdue(i)]
            summary = {
                "invoice_count": len(invoices),
                "open_invoice_count": len(open_invoices),
                "outstanding_balance": round(outstanding, 2),
                "overdue_invoice_count": len(overdue),
                "overdue_balance": round(sum(float(i.get("Balance", 0) or 0) for i in overdue), 2),
            }
            return json.dumps(summary, indent=2)
        except QBOError as exc:
            return json.dumps(_err(exc), indent=2)

    @mcp.resource(
        "qbo://summary/customers",
        name="customers-summary",
        description="Roster summary of active customers with their outstanding balances.",
        mime_type="application/json",
    )
    async def customers_resource() -> str:
        try:
            customers = await _collect_all(
                "customer", conditions=q.customer_conditions(active=True)
            )
            rows = [
                {
                    "id": c.get("Id"),
                    "display_name": c.get("DisplayName"),
                    "balance": float(c.get("Balance", 0) or 0),
                }
                for c in customers
            ]
            rows.sort(key=lambda r: r["balance"], reverse=True)
            summary = {
                "active_customer_count": len(rows),
                "total_receivable": round(sum(r["balance"] for r in rows), 2),
                "customers": rows,
            }
            return json.dumps(summary, indent=2)
        except QBOError as exc:
            return json.dumps(_err(exc), indent=2)

    return mcp


def _is_overdue(invoice: dict[str, Any]) -> bool:
    from datetime import date

    due = invoice.get("DueDate")
    if not due:
        return False
    try:
        year, month, day = (int(part) for part in str(due).split("-"))
        return date(year, month, day) < date.today()
    except (ValueError, TypeError):
        return False
