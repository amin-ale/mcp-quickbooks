from typing import Any

from typing_extensions import NotRequired, TypedDict


class ErrorInfo(TypedDict):
    message: str
    status: int | None
    code: str | None
    element: str | None
    detail: str | None
    retryable: bool
    suggestion: str


class CustomerResult(TypedDict):
    ok: bool
    customer: NotRequired[dict[str, Any]]
    error: NotRequired[ErrorInfo]


class InvoiceResult(TypedDict):
    ok: bool
    invoice: NotRequired[dict[str, Any]]
    error: NotRequired[ErrorInfo]


class PaymentResult(TypedDict):
    ok: bool
    payment: NotRequired[dict[str, Any]]
    error: NotRequired[ErrorInfo]


class CustomerListResult(TypedDict):
    ok: bool
    count: NotRequired[int]
    customers: NotRequired[list[dict[str, Any]]]
    start_position: NotRequired[int | None]
    max_results: NotRequired[int | None]
    error: NotRequired[ErrorInfo]


class InvoiceListResult(TypedDict):
    ok: bool
    count: NotRequired[int]
    invoices: NotRequired[list[dict[str, Any]]]
    start_position: NotRequired[int | None]
    max_results: NotRequired[int | None]
    error: NotRequired[ErrorInfo]


class PaymentListResult(TypedDict):
    ok: bool
    count: NotRequired[int]
    payments: NotRequired[list[dict[str, Any]]]
    start_position: NotRequired[int | None]
    max_results: NotRequired[int | None]
    error: NotRequired[ErrorInfo]
