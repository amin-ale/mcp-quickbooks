from __future__ import annotations

from mcp_quickbooks.errors import QBOError, parse_fault


def test_parse_fault_extracts_first_error():
    body = {
        "Fault": {
            "Error": [
                {"code": "6240", "Message": "Duplicate Name Exists Error", "Detail": "The name supplied already exists.", "element": "DisplayName"}
            ],
            "type": "ValidationFault",
        }
    }
    error = parse_fault(400, body)
    assert error.code == "6240"
    assert error.element == "DisplayName"
    assert error.retryable is False


def test_parse_fault_marks_5xx_retryable():
    error = parse_fault(503, {"Fault": {"Error": [{"code": "500", "Message": "temporary"}]}})
    assert error.retryable is True


def test_parse_fault_handles_oauth_error():
    error = parse_fault(400, {"error": "invalid_grant", "error_description": "expired"})
    assert "invalid_grant" in error.message


def test_to_response_includes_suggestion():
    error = QBOError("Object Not Found", status=404, code="404")
    response = error.to_response()
    assert response["ok"] is False
    assert response["error"]["status"] == 404
    assert response["error"]["suggestion"]


def test_parse_fault_without_fault_body():
    error = parse_fault(500, {"unexpected": "shape"})
    assert error.status == 500
    assert error.retryable is True
