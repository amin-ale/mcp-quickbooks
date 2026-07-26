from __future__ import annotations

import os

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from mcp_quickbooks.server import build_server

EXPECTED_TOOL_COUNT = 18


@pytest.fixture
def bare_environment(monkeypatch, tmp_path):
    for key in list(os.environ):
        if key.startswith("QBO_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


async def test_initialize_and_tools_list_without_credentials(bare_environment):
    async with create_connected_server_and_client_session(build_server()) as session:
        capabilities = session.get_server_capabilities()
        assert capabilities is not None
        assert capabilities.tools is not None

        listed = await session.list_tools()

    assert len(listed.tools) == EXPECTED_TOOL_COUNT
    assert {"create_invoice", "search_customers", "delete_payment"} <= {t.name for t in listed.tools}


async def test_tool_call_without_credentials_returns_structured_error(bare_environment):
    server = build_server()
    _, structured = await server.call_tool("get_invoice", {"invoice_id": "101"})
    assert structured["ok"] is False
    assert structured["error"]["status"] == 401
    assert "QBO_CLIENT_ID" in structured["error"]["message"]
    assert structured["error"]["suggestion"]


async def test_every_tool_declares_annotations_and_schemas(bare_environment):
    tools = await build_server().list_tools()
    for tool in tools:
        assert tool.description and len(tool.description.split()) >= 40
        assert tool.outputSchema
        assert tool.annotations is not None
        assert tool.annotations.readOnlyHint is not None
        assert tool.annotations.destructiveHint is not None
        assert tool.annotations.idempotentHint is not None
        assert tool.annotations.openWorldHint is True
        for name, spec in _schema_properties(tool.inputSchema):
            assert spec.get("description"), f"{tool.name}.{name} has no description"


async def test_read_tools_are_annotated_read_only(bare_environment):
    read_only = {
        tool.name for tool in await build_server().list_tools() if tool.annotations.readOnlyHint
    }
    assert read_only == {
        "get_customer",
        "get_invoice",
        "get_payment",
        "list_customers",
        "list_invoices",
        "list_payments",
        "search_customers",
        "search_invoices",
        "search_payments",
    }


def _schema_properties(schema):
    for name, spec in (schema.get("properties") or {}).items():
        yield name, spec
    for definition_name, definition in (schema.get("$defs") or {}).items():
        for name, spec in (definition.get("properties") or {}).items():
            yield f"{definition_name}.{name}", spec
