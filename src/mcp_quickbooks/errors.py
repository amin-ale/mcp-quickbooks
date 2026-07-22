from __future__ import annotations

from typing import Any

RETRYABLE_HTTP = {429, 500, 502, 503, 504}

SUGGESTIONS = {
    "401": "Access token is invalid or expired. Run the auth flow again or let the client refresh; verify QBO_CLIENT_ID/QBO_CLIENT_SECRET.",
    "403": "The token lacks the scope for this operation. Re-authorize including the accounting (and payment, if needed) scope.",
    "404": "The requested entity Id does not exist in this company. List or search first to obtain a valid Id.",
    "429": "QuickBooks throttled the request. The client backs off automatically; lower requests_per_minute if this persists.",
    "400": "QuickBooks rejected the payload. Inspect the field-level detail and correct the offending property.",
    "500": "QuickBooks returned a server error. This is retried automatically; if it persists the QBO API may be degraded.",
}


class QBOError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        code: str | None = None,
        detail: str | None = None,
        element: str | None = None,
        retryable: bool = False,
        raw: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.detail = detail
        self.element = element
        self.retryable = retryable
        self.raw = raw

    def to_response(self) -> dict[str, Any]:
        key = self.code or (str(self.status) if self.status else "")
        suggestion = SUGGESTIONS.get(key) or SUGGESTIONS.get(str(self.status) or "", "")
        return {
            "ok": False,
            "error": {
                "message": self.message,
                "status": self.status,
                "code": self.code,
                "element": self.element,
                "detail": self.detail,
                "retryable": self.retryable,
                "suggestion": suggestion,
            },
        }


class AuthError(QBOError):
    pass


class RateLimitError(QBOError):
    def __init__(self, message: str, *, retry_after: float | None = None, **kwargs: Any) -> None:
        super().__init__(message, status=429, code="429", retryable=True, **kwargs)
        self.retry_after = retry_after


def parse_fault(status: int, body: Any) -> QBOError:
    fault = None
    if isinstance(body, dict):
        fault = body.get("Fault") or body.get("fault")
    if fault:
        errors = fault.get("Error") or fault.get("error") or []
        if errors:
            first = errors[0]
            code = str(first.get("code") or first.get("Code") or status)
            message = first.get("Message") or first.get("message") or "QuickBooks request failed"
            detail = first.get("Detail") or first.get("detail")
            element = first.get("element") or first.get("Element")
            return QBOError(
                message,
                status=status,
                code=code,
                detail=detail,
                element=element,
                retryable=status in RETRYABLE_HTTP,
                raw=body,
            )
    message = f"QuickBooks request failed with HTTP {status}"
    if isinstance(body, dict):
        oauth_error = body.get("error")
        if oauth_error:
            desc = body.get("error_description") or ""
            return AuthError(
                f"{oauth_error}: {desc}".strip(": "),
                status=status,
                code=str(status),
                detail=desc,
                retryable=status in RETRYABLE_HTTP,
                raw=body,
            )
    return QBOError(
        message,
        status=status,
        code=str(status),
        retryable=status in RETRYABLE_HTTP,
        raw=body,
    )
