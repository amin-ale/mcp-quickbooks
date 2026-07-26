from __future__ import annotations

import json
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from .auth import AuthManager
from .client import QBOClient
from .config import Settings, load_settings
from .errors import QBOError
from .models import CustomerInput, InvoiceInput, PaymentInput
from .results import (
    CustomerListResult,
    CustomerResult,
    InvoiceListResult,
    InvoiceResult,
    PaymentListResult,
    PaymentResult,
)
from . import query as q

INSTRUCTIONS = (
    "Read and write QuickBooks Online accounting data (invoices, customers, payments) "
    "for the connected sandbox or production company. Reads are safe; create/update/delete "
    "tools mutate the company file. Always confirm the SyncToken from a fresh read before "
    "updating or deleting a transaction."
)

WEBSITE_URL = "https://amin-ale.github.io/portfolio-site/offer-mcp.html"

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"

READ_ONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)
ADDITIVE_WRITE = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=True,
)
DESTRUCTIVE_WRITE = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=True,
)

CustomerId = Annotated[
    str,
    Field(
        description=(
            "QuickBooks Customer Id, as returned by search_customers, list_customers, or create_customer. "
            "This is the numeric Id string, not the display name."
        )
    ),
]
InvoiceId = Annotated[
    str,
    Field(
        description=(
            "QuickBooks Invoice Id, as returned by search_invoices, list_invoices, or create_invoice. "
            "This is the internal Id, not the DocNumber printed on the invoice."
        )
    ),
]
PaymentId = Annotated[
    str,
    Field(
        description=(
            "QuickBooks Payment Id, as returned by search_payments, list_payments, or create_payment."
        )
    ),
]
CustomerSyncToken = Annotated[
    str,
    Field(
        description=(
            "SyncToken from a fresh get_customer call for this Id. QuickBooks rejects a stale token "
            "with error 5010, so re-read the customer instead of reusing an older token."
        )
    ),
]
InvoiceSyncToken = Annotated[
    str,
    Field(
        description=(
            "SyncToken from a fresh get_invoice call for this Id. QuickBooks rejects a stale token "
            "with error 5010, so re-read the invoice instead of reusing an older token."
        )
    ),
]
PaymentSyncToken = Annotated[
    str,
    Field(
        description=(
            "SyncToken from a fresh get_payment call for this Id. QuickBooks rejects a stale token "
            "with error 5010, so re-read the payment instead of reusing an older token."
        )
    ),
]
StartPosition = Annotated[
    int,
    Field(
        ge=1,
        description=(
            "One-based index of the first row to return. Page by adding max_results to it: "
            "with max_results 20, the second page starts at 21."
        ),
    ),
]
MaxResults = Annotated[
    int,
    Field(
        ge=1,
        le=1000,
        description=(
            "Maximum rows to return in this page, between 1 and 1000. QuickBooks serves at most "
            "1000 rows per query, so larger result sets need several calls."
        ),
    ),
]
MinDate = Annotated[
    str | None,
    Field(
        pattern=DATE_PATTERN,
        description="Earliest transaction date to include, inclusive, as YYYY-MM-DD. Omit for no lower bound.",
    ),
]
MaxDate = Annotated[
    str | None,
    Field(
        pattern=DATE_PATTERN,
        description="Latest transaction date to include, inclusive, as YYYY-MM-DD. Omit for no upper bound.",
    ),
]


def _ok(entity: str, value: Any) -> Any:
    return {"ok": True, entity: value}


def _err(exc: QBOError) -> Any:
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
        website_url=WEBSITE_URL,
        host=settings.http_host,
        port=settings.http_port,
        json_response=settings.http_json_response,
    )

    @mcp.tool(
        title="Create customer",
        description=(
            "Create a customer in the connected QuickBooks Online company. Use it before invoicing "
            "someone who is not on file yet, and run search_customers first so you do not create a "
            "second record for an existing customer. Write operation: it adds one Customer and changes "
            "nothing else. Not idempotent, because QuickBooks rejects a duplicate DisplayName with "
            "error 6240 rather than returning the existing customer. Returns the created customer with "
            "its new Id and SyncToken, or ok=false with an error and a suggested fix."
        ),
        annotations=ADDITIVE_WRITE,
    )
    async def create_customer(
        customer: Annotated[
            CustomerInput,
            Field(description="Customer fields to write. display_name is required and must be unique."),
        ],
    ) -> CustomerResult:
        try:
            return _ok("customer", await client.create("customer", customer.to_qbo()))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="Get customer",
        description=(
            "Read one customer by QuickBooks Id, including contact details, billing address, open "
            "balance, and the current SyncToken. Use it to inspect a customer, and to obtain the "
            "SyncToken that update_customer and delete_customer require. Read-only: nothing in the "
            "company file changes. The Id must already exist; an unknown Id returns ok=false with "
            "status 404, so resolve names through search_customers or list_customers first."
        ),
        annotations=READ_ONLY,
    )
    async def get_customer(customer_id: CustomerId) -> CustomerResult:
        try:
            return _ok("customer", await client.read("customer", customer_id))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="Update customer",
        description=(
            "Update an existing customer. Use it to correct contact details, addresses, or the display "
            "name. Write operation that overwrites the fields you supply on the live record and leaves "
            "omitted fields unchanged, so it is a sparse update rather than a replacement. Not "
            "idempotent: a successful write increments the SyncToken, so the same call cannot be "
            "replayed. Requires the Id plus the SyncToken from a fresh get_customer; a stale token "
            "fails with error 5010."
        ),
        annotations=DESTRUCTIVE_WRITE,
    )
    async def update_customer(
        customer_id: CustomerId,
        sync_token: CustomerSyncToken,
        customer: Annotated[
            CustomerInput,
            Field(
                description=(
                    "Fields to change. display_name is required on this payload, so resend the current "
                    "name unless you intend to rename the customer."
                )
            ),
        ],
    ) -> CustomerResult:
        payload = customer.to_qbo()
        payload["Id"] = customer_id
        payload["SyncToken"] = sync_token
        try:
            return _ok("customer", await client.update("customer", payload))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="Deactivate customer",
        description=(
            "Deactivate a customer. QuickBooks Online has no hard delete for customers, so this sets "
            "Active to false, which hides the customer from pick lists while keeping their invoices, "
            "payments, and history intact. Use it to retire a customer, not to erase data. Write "
            "operation and not idempotent: it needs the SyncToken from a fresh get_customer, and that "
            "token changes on success. Deactivated customers remain readable through search_customers "
            "with active=false."
        ),
        annotations=DESTRUCTIVE_WRITE,
    )
    async def delete_customer(customer_id: CustomerId, sync_token: CustomerSyncToken) -> CustomerResult:
        payload = {"Id": customer_id, "SyncToken": sync_token, "Active": False}
        try:
            return _ok("customer", await client.update("customer", payload))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="List customers",
        description=(
            "List customers, most recently updated first, one page at a time. Use it to browse the "
            "roster or to find an Id when you have nothing to filter on; prefer search_customers when "
            "you do. Read-only. Paging is caller-driven through start_position and max_results, and the "
            "result reports how many rows came back, so keep requesting pages until fewer than "
            "max_results rows are returned. Both active and inactive customers are included."
        ),
        annotations=READ_ONLY,
    )
    async def list_customers(
        start_position: StartPosition = 1, max_results: MaxResults = 20
    ) -> CustomerListResult:
        statement = q.build_query(
            "customer",
            order_by="MetaData.LastUpdatedTime DESC",
            start_position=start_position,
            max_results=max_results,
        )
        return await _run_list("customer", "customers", statement)

    @mcp.tool(
        title="Search customers",
        description=(
            "Find customers by display-name prefix, exact primary email, or active flag. Use it to turn "
            "a name or email an agent was given into a customer Id, and to check for an existing record "
            "before create_customer. Read-only. Filters combine with AND, and name_contains is a prefix "
            "match because the QuickBooks query language only supports a trailing wildcard. Calling it "
            "with no filters returns the whole roster one page at a time."
        ),
        annotations=READ_ONLY,
    )
    async def search_customers(
        name_contains: Annotated[
            str | None,
            Field(
                description=(
                    "Start of the customer display name. QuickBooks matches with a trailing wildcard "
                    "only, so substring and suffix matches are not supported."
                )
            ),
        ] = None,
        email: Annotated[
            str | None,
            Field(
                description=(
                    "Exact primary email address to match. Partial or domain-only matching is not "
                    "supported."
                )
            ),
        ] = None,
        active: Annotated[
            bool | None,
            Field(
                description=(
                    "Filter on the QuickBooks Active flag: true returns only active customers, false "
                    "only deactivated ones, and omitting it returns both."
                )
            ),
        ] = None,
        start_position: StartPosition = 1,
        max_results: MaxResults = 20,
    ) -> CustomerListResult:
        conditions = q.customer_conditions(name_contains=name_contains, email=email, active=active)
        statement = q.build_query(
            "customer", conditions=conditions, start_position=start_position, max_results=max_results
        )
        return await _run_list("customer", "customers", statement)

    @mcp.tool(
        title="Create invoice",
        description=(
            "Create an invoice for an existing customer with one or more line items. Use it after "
            "resolving the customer Id with search_customers or create_customer. Write operation with "
            "real accounting effect: it posts a receivable against the company file. Not idempotent, so "
            "calling it twice bills the customer twice. Every line needs an amount, and a line without "
            "an item_id falls back to the default sales item. QuickBooks assigns the DocNumber, totals, "
            "and (unless due_date is given) the due date from the customer's payment terms."
        ),
        annotations=ADDITIVE_WRITE,
    )
    async def create_invoice(
        invoice: Annotated[
            InvoiceInput,
            Field(description="Invoice to create: the customer Id plus at least one line item."),
        ],
    ) -> InvoiceResult:
        try:
            return _ok("invoice", await client.create("invoice", invoice.to_qbo()))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="Get invoice",
        description=(
            "Read one invoice by QuickBooks Id, including its lines, totals, remaining balance, due "
            "date, and the current SyncToken. Use it to check whether an invoice is still open, and to "
            "obtain the SyncToken that update_invoice and delete_invoice require. Read-only. An unknown "
            "Id returns ok=false with status 404; find the Id with search_invoices (which also matches "
            "on DocNumber) or list_invoices."
        ),
        annotations=READ_ONLY,
    )
    async def get_invoice(invoice_id: InvoiceId) -> InvoiceResult:
        try:
            return _ok("invoice", await client.read("invoice", invoice_id))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="Update invoice",
        description=(
            "Replace the contents of an existing invoice. Use it to correct amounts, dates, or the "
            "billing customer. Write operation that overwrites the live record: the line array is "
            "replaced wholesale, so send every line the invoice should end with or the omitted ones are "
            "dropped and the total changes. Not idempotent, and it requires the Id plus the SyncToken "
            "from a fresh get_invoice; a stale token fails with error 5010. Payments already linked to "
            "the invoice are not adjusted."
        ),
        annotations=DESTRUCTIVE_WRITE,
    )
    async def update_invoice(
        invoice_id: InvoiceId,
        sync_token: InvoiceSyncToken,
        invoice: Annotated[
            InvoiceInput,
            Field(
                description=(
                    "Full replacement contents for the invoice, including every line it should end "
                    "with, not only the changed ones."
                )
            ),
        ],
    ) -> InvoiceResult:
        payload = invoice.to_qbo()
        payload["Id"] = invoice_id
        payload["SyncToken"] = sync_token
        try:
            return _ok("invoice", await client.update("invoice", payload, sparse=False))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="Delete invoice",
        description=(
            "Delete an invoice permanently from the company file. Use it only for an invoice raised in "
            "error: this server cannot undo it, and voiding or issuing a credit memo is usually the "
            "correct accounting action for an invoice the customer has already seen. Write operation "
            "and not idempotent: it needs the SyncToken from a fresh get_invoice, and a repeat call for "
            "the same Id fails because the invoice no longer exists. Payments linked to it lose that link."
        ),
        annotations=DESTRUCTIVE_WRITE,
    )
    async def delete_invoice(invoice_id: InvoiceId, sync_token: InvoiceSyncToken) -> InvoiceResult:
        try:
            return _ok("invoice", await client.delete("invoice", invoice_id, sync_token))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="List invoices",
        description=(
            "List invoices, most recent transaction date first, one page at a time. Use it to review "
            "recent billing when you have nothing to filter on; prefer search_invoices when you can "
            "filter by customer, date, or document number. Read-only. Paging is caller-driven through "
            "start_position and max_results, so keep requesting pages until fewer than max_results rows "
            "come back. Paid and unpaid invoices are both included; read the Balance field to tell them apart."
        ),
        annotations=READ_ONLY,
    )
    async def list_invoices(
        start_position: StartPosition = 1, max_results: MaxResults = 20
    ) -> InvoiceListResult:
        statement = q.build_query(
            "invoice", order_by="TxnDate DESC", start_position=start_position, max_results=max_results
        )
        return await _run_list("invoice", "invoices", statement)

    @mcp.tool(
        title="Search invoices",
        description=(
            "Find invoices by customer Id, transaction-date range, or document number. Use it to answer "
            "what a customer was billed in a period, or to turn a document number into an invoice Id. "
            "Read-only. Filters combine with AND and the date bounds are inclusive. Payment status "
            "cannot be filtered here: read the Balance field on each result, where zero means settled."
        ),
        annotations=READ_ONLY,
    )
    async def search_invoices(
        customer_id: Annotated[
            str | None,
            Field(description="Restrict results to invoices billed to this QuickBooks Customer Id."),
        ] = None,
        min_date: MinDate = None,
        max_date: MaxDate = None,
        doc_number: Annotated[
            str | None,
            Field(
                description=(
                    "Exact document number printed on the invoice, for example 1042. Matched exactly, "
                    "not as a prefix."
                )
            ),
        ] = None,
        start_position: StartPosition = 1,
        max_results: MaxResults = 20,
    ) -> InvoiceListResult:
        conditions = q.invoice_conditions(
            customer_id=customer_id, min_date=min_date, max_date=max_date, doc_number=doc_number
        )
        statement = q.build_query(
            "invoice", conditions=conditions, start_position=start_position, max_results=max_results
        )
        return await _run_list("invoice", "invoices", statement)

    @mcp.tool(
        title="Record payment",
        description=(
            "Record a payment received from a customer, optionally applied against a specific invoice. "
            "Use it once the money has actually arrived, after confirming the invoice Id with "
            "get_invoice or search_invoices. Write operation with real accounting effect: it posts cash "
            "against the customer and reduces the linked invoice balance. Not idempotent, so a repeated "
            "call records a second payment. Supplying invoice_id links the whole total_amount to that "
            "invoice; omitting it leaves an unapplied credit on the customer."
        ),
        annotations=ADDITIVE_WRITE,
    )
    async def create_payment(
        payment: Annotated[
            PaymentInput,
            Field(
                description=(
                    "Payment to record: the customer Id, the total received, and optionally the invoice "
                    "it settles."
                )
            ),
        ],
    ) -> PaymentResult:
        try:
            return _ok("payment", await client.create("payment", payment.to_qbo()))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="Get payment",
        description=(
            "Read one payment by QuickBooks Id, including the total, transaction date, linked "
            "transactions, and the current SyncToken. Use it to confirm which invoice a payment was "
            "applied to, and to obtain the SyncToken that update_payment and delete_payment require. "
            "Read-only. An unknown Id returns ok=false with status 404; find the Id with search_payments "
            "or list_payments."
        ),
        annotations=READ_ONLY,
    )
    async def get_payment(payment_id: PaymentId) -> PaymentResult:
        try:
            return _ok("payment", await client.read("payment", payment_id))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="Update payment",
        description=(
            "Replace the contents of an existing payment. Use it to correct an amount, a date, or the "
            "invoice a payment was applied to. Write operation that overwrites the live record: the "
            "amount and linked transactions are replaced with what you send, so leaving invoice_id out "
            "unlinks the payment and reopens that invoice's balance. Not idempotent, and it requires "
            "the Id plus the SyncToken from a fresh get_payment; a stale token fails with error 5010."
        ),
        annotations=DESTRUCTIVE_WRITE,
    )
    async def update_payment(
        payment_id: PaymentId,
        sync_token: PaymentSyncToken,
        payment: Annotated[
            PaymentInput,
            Field(
                description=(
                    "Full replacement contents for the payment, including the invoice link it should "
                    "keep."
                )
            ),
        ],
    ) -> PaymentResult:
        payload = payment.to_qbo()
        payload["Id"] = payment_id
        payload["SyncToken"] = sync_token
        try:
            return _ok("payment", await client.update("payment", payload, sparse=False))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="Delete payment",
        description=(
            "Delete a payment permanently from the company file. Use it only for a payment recorded in "
            "error, and expect any invoice it settled to go back to unpaid for that amount. This server "
            "cannot undo the deletion. Write operation and not idempotent: it needs the SyncToken from "
            "a fresh get_payment, and a repeat call for the same Id fails because the payment no longer "
            "exists."
        ),
        annotations=DESTRUCTIVE_WRITE,
    )
    async def delete_payment(payment_id: PaymentId, sync_token: PaymentSyncToken) -> PaymentResult:
        try:
            return _ok("payment", await client.delete("payment", payment_id, sync_token))
        except QBOError as exc:
            return _err(exc)

    @mcp.tool(
        title="List payments",
        description=(
            "List payments, most recent transaction date first, one page at a time. Use it to review "
            "recent cash receipts when you have nothing to filter on; prefer search_payments when you "
            "can filter by customer or date. Read-only. Paging is caller-driven through start_position "
            "and max_results, so keep requesting pages until fewer than max_results rows come back."
        ),
        annotations=READ_ONLY,
    )
    async def list_payments(
        start_position: StartPosition = 1, max_results: MaxResults = 20
    ) -> PaymentListResult:
        statement = q.build_query(
            "payment", order_by="TxnDate DESC", start_position=start_position, max_results=max_results
        )
        return await _run_list("payment", "payments", statement)

    @mcp.tool(
        title="Search payments",
        description=(
            "Find payments by customer Id or transaction-date range. Use it to reconcile what a "
            "customer has paid over a period, or to locate the payment that settled an invoice. "
            "Read-only. Filters combine with AND and the date bounds are inclusive. Which invoice a "
            "payment was applied to is not a filter: read the LinkedTxn entries on each result."
        ),
        annotations=READ_ONLY,
    )
    async def search_payments(
        customer_id: Annotated[
            str | None,
            Field(description="Restrict results to payments received from this QuickBooks Customer Id."),
        ] = None,
        min_date: MinDate = None,
        max_date: MaxDate = None,
        start_position: StartPosition = 1,
        max_results: MaxResults = 20,
    ) -> PaymentListResult:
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

    async def _run_list(entity: str, plural: str, statement: str) -> Any:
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
