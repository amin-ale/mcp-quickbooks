from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


def _prune(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if v is not None}


class CustomerInput(BaseModel):
    display_name: str = Field(description="Unique display name shown on invoices and lists.")
    given_name: str | None = Field(default=None, description="First name of the contact.")
    family_name: str | None = Field(default=None, description="Last name of the contact.")
    company_name: str | None = Field(default=None, description="Legal company name.")
    email: str | None = Field(default=None, description="Primary billing email address.")
    phone: str | None = Field(default=None, description="Primary phone number.")
    billing_line1: str | None = Field(default=None, description="Billing address street line.")
    billing_city: str | None = Field(default=None, description="Billing address city.")
    billing_country_subdivision: str | None = Field(
        default=None, description="Billing state/province code, e.g. ON or CA."
    )
    billing_postal_code: str | None = Field(default=None, description="Billing postal or ZIP code.")

    def to_qbo(self) -> dict[str, Any]:
        body: dict[str, Any] = {"DisplayName": self.display_name}
        body.update(
            _prune(
                {
                    "GivenName": self.given_name,
                    "FamilyName": self.family_name,
                    "CompanyName": self.company_name,
                }
            )
        )
        if self.email:
            body["PrimaryEmailAddr"] = {"Address": self.email}
        if self.phone:
            body["PrimaryPhone"] = {"FreeFormNumber": self.phone}
        addr = _prune(
            {
                "Line1": self.billing_line1,
                "City": self.billing_city,
                "CountrySubDivisionCode": self.billing_country_subdivision,
                "PostalCode": self.billing_postal_code,
            }
        )
        if addr:
            body["BillAddr"] = addr
        return body


class InvoiceLineInput(BaseModel):
    amount: float = Field(description="Line amount in the company's home currency.")
    description: str | None = Field(default=None, description="Line item description.")
    item_id: str | None = Field(default=None, description="QBO Item Id being sold on this line.")
    quantity: float | None = Field(default=None, description="Quantity of the item.")
    unit_price: float | None = Field(default=None, description="Unit price of the item.")

    def to_qbo(self) -> dict[str, Any]:
        detail: dict[str, Any] = {}
        if self.item_id:
            detail["ItemRef"] = {"value": self.item_id}
        detail.update(_prune({"Qty": self.quantity, "UnitPrice": self.unit_price}))
        line: dict[str, Any] = {
            "Amount": self.amount,
            "DetailType": "SalesItemLineDetail",
            "SalesItemLineDetail": detail or {"ItemRef": {"value": "1"}},
        }
        if self.description:
            line["Description"] = self.description
        return line


class InvoiceInput(BaseModel):
    customer_id: str = Field(description="QBO Customer Id the invoice is billed to.")
    lines: list[InvoiceLineInput] = Field(description="One or more invoice line items.")
    due_date: str | None = Field(default=None, description="Due date in YYYY-MM-DD format.")
    txn_date: str | None = Field(default=None, description="Transaction date in YYYY-MM-DD format.")
    customer_memo: str | None = Field(default=None, description="Message shown to the customer.")
    email: str | None = Field(default=None, description="Override the customer's billing email for this invoice.")

    def to_qbo(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "CustomerRef": {"value": self.customer_id},
            "Line": [line.to_qbo() for line in self.lines],
        }
        body.update(_prune({"DueDate": self.due_date, "TxnDate": self.txn_date}))
        if self.customer_memo:
            body["CustomerMemo"] = {"value": self.customer_memo}
        if self.email:
            body["BillEmail"] = {"Address": self.email}
        return body


class PaymentInput(BaseModel):
    customer_id: str = Field(description="QBO Customer Id the payment is received from.")
    total_amount: float = Field(description="Total amount of the payment received.")
    invoice_id: str | None = Field(default=None, description="Invoice Id this payment settles.")
    txn_date: str | None = Field(default=None, description="Payment date in YYYY-MM-DD format.")

    def to_qbo(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "CustomerRef": {"value": self.customer_id},
            "TotalAmt": self.total_amount,
        }
        if self.txn_date:
            body["TxnDate"] = self.txn_date
        if self.invoice_id:
            body["Line"] = [
                {
                    "Amount": self.total_amount,
                    "LinkedTxn": [{"TxnId": self.invoice_id, "TxnType": "Invoice"}],
                }
            ]
        return body


class EntityRef(BaseModel):
    entity: str
    id: str
    sync_token: str
