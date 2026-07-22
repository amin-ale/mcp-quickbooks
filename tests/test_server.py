from __future__ import annotations

import json


async def _call(server, name, args):
    _, structured = await server.call_tool(name, args)
    return structured


async def _resource(server, uri):
    contents = await server.read_resource(uri)
    return json.loads(contents[0].content)


async def test_tool_and_resource_inventory(server):
    tools = {t.name for t in await server.list_tools()}
    for entity, plural in (("customer", "customers"), ("invoice", "invoices"), ("payment", "payments")):
        for verb in ("create", "get", "update", "delete"):
            assert f"{verb}_{entity}" in tools
        assert f"list_{plural}" in tools
        assert f"search_{plural}" in tools
    resources = {str(r.uri) for r in await server.list_resources()}
    assert resources == {"qbo://company", "qbo://summary/receivables", "qbo://summary/customers"}


async def test_create_customer_flow(server, fake):
    result = await _call(
        server,
        "create_customer",
        {"customer": {"display_name": "Delta Robotics", "email": "pay@delta.example"}},
    )
    assert result["ok"] is True
    assert result["customer"]["DisplayName"] == "Delta Robotics"
    assert result["customer"]["PrimaryEmailAddr"]["Address"] == "pay@delta.example"


async def test_create_customer_duplicate_returns_structured_error(server):
    result = await _call(server, "create_customer", {"customer": {"display_name": "Aurora Design Studio"}})
    assert result["ok"] is False
    assert result["error"]["code"] == "6240"
    assert result["error"]["suggestion"]


async def test_get_invoice(server):
    result = await _call(server, "get_invoice", {"invoice_id": "101"})
    assert result["ok"] is True
    assert result["invoice"]["DocNumber"] == "1042"


async def test_get_invoice_not_found(server):
    result = await _call(server, "get_invoice", {"invoice_id": "888"})
    assert result["ok"] is False
    assert result["error"]["status"] == 404
    assert "list or search" in result["error"]["suggestion"].lower()


async def test_create_and_pay_invoice_end_to_end(server):
    created = await _call(
        server,
        "create_invoice",
        {
            "invoice": {
                "customer_id": "1",
                "due_date": "2026-08-01",
                "lines": [{"amount": 500.0, "description": "Sprint work", "item_id": "1"}],
            }
        },
    )
    assert created["ok"] is True
    invoice_id = created["invoice"]["Id"]
    assert created["invoice"]["TotalAmt"] == 500.0

    payment = await _call(
        server,
        "create_payment",
        {"payment": {"customer_id": "1", "total_amount": 500.0, "invoice_id": invoice_id}},
    )
    assert payment["ok"] is True
    assert payment["payment"]["Line"][0]["LinkedTxn"][0]["TxnId"] == invoice_id


async def test_update_invoice_replaces_lines(server):
    fresh = await _call(server, "get_invoice", {"invoice_id": "103"})
    sync = fresh["invoice"]["SyncToken"]
    result = await _call(
        server,
        "update_invoice",
        {
            "invoice_id": "103",
            "sync_token": sync,
            "invoice": {"customer_id": "3", "lines": [{"amount": 999.0, "item_id": "1"}]},
        },
    )
    assert result["ok"] is True
    assert result["invoice"]["SyncToken"] == "1"
    assert result["invoice"]["TotalAmt"] == 999.0


async def test_update_invoice_stale_synctoken(server):
    result = await _call(
        server,
        "update_invoice",
        {
            "invoice_id": "101",
            "sync_token": "42",
            "invoice": {"customer_id": "1", "lines": [{"amount": 1.0, "item_id": "1"}]},
        },
    )
    assert result["ok"] is False
    assert result["error"]["code"] == "5010"


async def test_delete_invoice(server):
    result = await _call(server, "delete_invoice", {"invoice_id": "103", "sync_token": "0"})
    assert result["ok"] is True
    assert result["invoice"]["status"] == "Deleted"
    gone = await _call(server, "get_invoice", {"invoice_id": "103"})
    assert gone["ok"] is False


async def test_delete_customer_deactivates(server):
    result = await _call(server, "delete_customer", {"customer_id": "1", "sync_token": "0"})
    assert result["ok"] is True
    assert result["customer"]["Active"] is False


async def test_list_customers_pagination(server):
    page = await _call(server, "list_customers", {"start_position": 1, "max_results": 2})
    assert page["ok"] is True
    assert page["count"] == 2
    assert len(page["customers"]) == 2


async def test_search_customers_by_name_prefix(server):
    result = await _call(server, "search_customers", {"name_contains": "Aur"})
    assert result["ok"] is True
    assert result["count"] == 1
    assert result["customers"][0]["DisplayName"] == "Aurora Design Studio"


async def test_search_customers_active_filter(server):
    result = await _call(server, "search_customers", {"active": True})
    names = {c["DisplayName"] for c in result["customers"]}
    assert "Cedar & Co Bakery" not in names
    assert "Aurora Design Studio" in names


async def test_search_invoices_by_customer(server):
    result = await _call(server, "search_invoices", {"customer_id": "1"})
    assert result["ok"] is True
    assert all(i["CustomerRef"]["value"] == "1" for i in result["invoices"])


async def test_search_invoices_date_range(server):
    result = await _call(server, "search_invoices", {"min_date": "2026-06-01", "max_date": "2026-07-31"})
    dates = [i["TxnDate"] for i in result["invoices"]]
    assert dates
    assert all("2026-06-01" <= d <= "2026-07-31" for d in dates)


async def test_search_payments_by_customer(server):
    result = await _call(server, "search_payments", {"customer_id": "2"})
    assert result["ok"] is True
    assert result["count"] == 1


async def test_company_resource(server):
    data = await _resource(server, "qbo://company")
    assert data["company_name"] == "Sandbox Roasters Inc."
    assert data["country"] == "CA"


async def test_receivables_resource(server):
    data = await _resource(server, "qbo://summary/receivables")
    assert data["invoice_count"] == 3
    assert data["open_invoice_count"] == 2
    assert data["outstanding_balance"] == 1560.5


async def test_customers_resource_ranked(server):
    data = await _resource(server, "qbo://summary/customers")
    balances = [c["balance"] for c in data["customers"]]
    assert balances == sorted(balances, reverse=True)
    assert data["active_customer_count"] == 2


async def test_receivables_resource_paginates_beyond_one_page(server, fake):
    fake.store["invoice"].clear()
    fake.seed_invoices(2500, balance=10.0)
    data = await _resource(server, "qbo://summary/receivables")
    assert data["invoice_count"] == 2500
    assert data["open_invoice_count"] == 2500
    assert data["outstanding_balance"] == 25000.0


async def test_customers_resource_paginates_beyond_one_page(server, fake):
    fake.store["customer"].clear()
    fake.seed_customers(2500, balance=4.0)
    data = await _resource(server, "qbo://summary/customers")
    assert data["active_customer_count"] == 2500
    assert data["total_receivable"] == 10000.0
