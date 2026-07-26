from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


def _prune(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if v is not None}


class CustomerInput(BaseModel):
    display_name: str = Field(
        description=(
            "Display name shown on invoices and in pick lists. Must be unique in the company: "
            "QuickBooks rejects a duplicate with error 6240."
        )
    )
    given_name: str | None = Field(default=None, description="First name of the contact person.")
    family_name: str | None = Field(default=None, description="Last name of the contact person.")
    company_name: str | None = Field(default=None, description="Legal company name, if different from display_name.")
    email: str | None = Field(
        default=None, description="Primary billing email address, used when an invoice is emailed."
    )
    phone: str | None = Field(default=None, description="Primary phone number, free-form.")
    billing_line1: str | None = Field(default=None, description="Billing address street line.")
    billing_city: str | None = Field(default=None, description="Billing address city.")
    billing_country_subdivision: str | None = Field(
        default=None, description="Billing state or province code, for example ON or CA."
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
    amount: float = Field(
        description=(
            "Line total in the company's home currency. Set it to quantity times unit_price when you "
            "supply both; QuickBooks bills the amount given here."
        )
    )
    description: str | None = Field(default=None, description="Line text shown to the customer.")
    item_id: str | None = Field(
        default=None,
        description="QuickBooks Item Id sold on this line. Item 1 is used when omitted.",
    )
    quantity: float | None = Field(default=None, description="Number of units sold on this line.")
    unit_price: float | None = Field(default=None, description="Price per unit before tax.")

    def to_qbo(self) -> dict[str, Any]:
        detail: dict[str, Any] = {"ItemRef": {"value": self.item_id or "1"}}
        detail.update(_prune({"Qty": self.quantity, "UnitPrice": self.unit_price}))
        line: dict[str, Any] = {
            "Amount": self.amount,
            "DetailType": "SalesItemLineDetail",
            "SalesItemLineDetail": detail,
        }
        if self.description:
            line["Description"] = self.description
        return line


class InvoiceInput(BaseModel):
    customer_id: str = Field(
        description="QuickBooks Customer Id the invoice is billed to. The customer must already exist."
    )
    lines: list[InvoiceLineInput] = Field(
        min_length=1,
        description="Invoice line items, at least one. On an update these replace the existing lines.",
    )
    due_date: str | None = Field(
        default=None,
        pattern=DATE_PATTERN,
        description=(
            "Payment due date as YYYY-MM-DD. QuickBooks derives it from the customer's payment terms "
            "when omitted."
        ),
    )
    txn_date: str | None = Field(
        default=None,
        pattern=DATE_PATTERN,
        description="Invoice date as YYYY-MM-DD. Defaults to today in the company's time zone.",
    )
    customer_memo: str | None = Field(default=None, description="Message printed on the invoice for the customer.")
    email: str | None = Field(
        default=None, description="Send this invoice to this address instead of the customer's billing email."
    )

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
    customer_id: str = Field(description="QuickBooks Customer Id the payment was received from.")
    total_amount: float = Field(
        gt=0, description="Amount received, in the company's home currency. Must be greater than zero."
    )
    invoice_id: str | None = Field(
        default=None,
        description=(
            "Invoice Id this payment settles. The full total_amount is applied to it. Omit to leave the "
            "payment unapplied as a customer credit."
        ),
    )
    txn_date: str | None = Field(
        default=None,
        pattern=DATE_PATTERN,
        description="Date the payment was received, as YYYY-MM-DD. Defaults to today.",
    )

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
