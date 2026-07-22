from __future__ import annotations

import pytest

from mcp_quickbooks.errors import QBOError, RateLimitError


async def test_read_returns_unwrapped_entity(client):
    invoice = await client.read("invoice", "101")
    assert invoice["Id"] == "101"
    assert invoice["DocNumber"] == "1042"


async def test_create_assigns_id_and_synctoken(client):
    payload = {"CustomerRef": {"value": "1"}, "Line": [{"Amount": 50, "DetailType": "SalesItemLineDetail", "SalesItemLineDetail": {"ItemRef": {"value": "1"}}}]}
    created = await client.create("invoice", payload)
    assert created["Id"]
    assert created["SyncToken"] == "0"
    assert created["TotalAmt"] == 50


async def test_update_requires_id_and_synctoken(client):
    with pytest.raises(QBOError) as exc:
        await client.update("invoice", {"CustomerRef": {"value": "1"}})
    assert exc.value.status == 400


async def test_update_bumps_synctoken(client):
    updated = await client.update("customer", {"Id": "1", "SyncToken": "0", "PrimaryPhone": {"FreeFormNumber": "999"}})
    assert updated["SyncToken"] == "1"
    assert updated["PrimaryPhone"]["FreeFormNumber"] == "999"


async def test_stale_synctoken_raises(client):
    with pytest.raises(QBOError) as exc:
        await client.update("customer", {"Id": "1", "SyncToken": "9", "GivenName": "X"})
    assert exc.value.code == "5010"


async def test_delete_customer_is_rejected(client):
    with pytest.raises(QBOError) as exc:
        await client.delete("customer", "1", "0")
    assert exc.value.status == 400
    assert "deactivate" in exc.value.message.lower()


async def test_delete_invoice_succeeds(client):
    result = await client.delete("invoice", "103", "0")
    assert result["status"] == "Deleted"


async def test_read_missing_raises_not_found(client):
    with pytest.raises(QBOError) as exc:
        await client.read("invoice", "999999")
    assert exc.value.status == 404
    assert exc.value.code == "610"


async def test_rate_limit_retries_and_honors_retry_after(client, fake, sleeper):
    fake.inject_rate_limit(retry_after="2", times=2)
    invoice = await client.read("invoice", "101")
    assert invoice["Id"] == "101"
    assert sleeper.calls == [2.0, 2.0]


async def test_rate_limit_exhausts_retries(client, fake, settings):
    fake.inject_rate_limit(retry_after="0", times=settings.max_retries + 1)
    with pytest.raises(RateLimitError) as exc:
        await client.read("invoice", "101")
    assert exc.value.status == 429


async def test_server_error_is_retried(client, fake, sleeper):
    fake.inject(500, {"Fault": {"Error": [{"code": "500", "Message": "server error"}]}}, times=1)
    invoice = await client.read("invoice", "101")
    assert invoice["Id"] == "101"
    assert len(sleeper.calls) == 1


async def test_401_triggers_refresh_and_retry(client, fake):
    fake.inject(401, {"Fault": {"Error": [{"code": "3200", "Message": "token expired"}]}}, times=1)
    invoice = await client.read("invoice", "101")
    assert invoice["Id"] == "101"


async def test_query_returns_page(client):
    response = await client.query("SELECT * FROM Invoice STARTPOSITION 1 MAXRESULTS 10")
    assert response["Invoice"]
    assert response["startPosition"] == 1


async def test_company_info(client):
    info = await client.company_info()
    assert info["CompanyName"] == "Sandbox Roasters Inc."
