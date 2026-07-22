from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path
from typing import Any

import httpx

FIXTURES = Path(__file__).parent / "fixtures"

ENTITY_KEYS = {"invoice": "Invoice", "customer": "Customer", "payment": "Payment"}


def _load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class InjectedResponse:
    def __init__(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self.body = body
        self.headers = headers or {}


class FakeQBO:
    def __init__(self, *, realm_id: str = "4620816365000000000") -> None:
        self.realm_id = realm_id
        self.company = _load("companyinfo.json")
        self.store: dict[str, dict[str, dict[str, Any]]] = {
            "customer": {c["Id"]: dict(c) for c in _load("customers.json")},
            "invoice": {i["Id"]: dict(i) for i in _load("invoices.json")},
            "payment": {p["Id"]: dict(p) for p in _load("payments.json")},
        }
        self._counters = {"customer": 1000, "invoice": 2000, "payment": 3000}
        self._injected: deque[InjectedResponse] = deque()
        self.request_log: list[tuple[str, str]] = []
        self.access_token = "sandbox-access-token-0"
        self.refresh_token = "sandbox-refresh-token-0"
        self._token_counter = 0

    def seed_invoices(self, count: int, *, balance: float, start_id: int = 500000) -> None:
        for offset in range(count):
            entity_id = str(start_id + offset)
            self.store["invoice"][entity_id] = {
                "Id": entity_id,
                "SyncToken": "0",
                "DocNumber": f"BULK-{offset}",
                "TxnDate": "2026-01-01",
                "TotalAmt": balance,
                "Balance": balance,
                "CustomerRef": {"value": "1", "name": "Bulk Customer"},
            }

    def seed_customers(self, count: int, *, balance: float, start_id: int = 500000) -> None:
        for offset in range(count):
            entity_id = str(start_id + offset)
            self.store["customer"][entity_id] = {
                "Id": entity_id,
                "SyncToken": "0",
                "DisplayName": f"Bulk Customer {offset}",
                "Active": True,
                "Balance": balance,
            }

    def inject(self, status: int, body: Any, *, headers: dict[str, str] | None = None, times: int = 1) -> None:
        for _ in range(times):
            self._injected.append(InjectedResponse(status, body, headers))

    def inject_rate_limit(self, *, retry_after: str = "0", times: int = 1) -> None:
        body = {"Fault": {"Error": [{"code": "429", "Message": "Throttle exceeded"}], "type": "ValidationFault"}}
        self.inject(429, body, headers={"Retry-After": retry_after}, times=times)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _next_id(self, entity: str) -> str:
        self._counters[entity] += 1
        return str(self._counters[entity])

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.request_log.append((request.method, request.url.path))
        if self._injected:
            forced = self._injected.popleft()
            return httpx.Response(forced.status, json=forced.body, headers=forced.headers)

        path = request.url.path
        if path.endswith("/tokens/bearer"):
            return self._token(request)
        if path.endswith("/tokens/revoke"):
            return httpx.Response(200, json={})

        marker = f"/v3/company/{self.realm_id}/"
        if marker not in path:
            return self._fault(404, "3200", f"Unknown route {path}")
        remainder = path.split(marker, 1)[1]
        segments = [s for s in remainder.split("/") if s]

        if segments[0] == "companyinfo":
            return httpx.Response(200, json={"CompanyInfo": self.company, "time": "2026-07-21T00:00:00-04:00"})
        if segments[0] == "query":
            return self._query(request.url.params.get("query", ""))

        entity = segments[0].lower()
        if entity not in self.store:
            return self._fault(400, "3200", f"Unsupported entity {entity}")

        if request.method == "GET" and len(segments) == 2:
            return self._read(entity, segments[1])
        if request.method == "POST":
            operation = request.url.params.get("operation")
            body = json.loads(request.content or b"{}")
            if operation == "delete":
                return self._delete(entity, body)
            if "Id" in body:
                return self._update(entity, body)
            return self._create(entity, body)
        return self._fault(400, "3200", "Unsupported operation")

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = dict(x.split("=", 1) for x in request.content.decode().split("&") if "=" in x)
        grant = form.get("grant_type")
        if grant == "authorization_code" and form.get("code") == "bad-code":
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "code expired"})
        self._token_counter += 1
        self.access_token = f"sandbox-access-token-{self._token_counter}"
        return httpx.Response(
            200,
            json={
                "access_token": self.access_token,
                "refresh_token": self.refresh_token,
                "token_type": "bearer",
                "expires_in": 3600,
                "x_refresh_token_expires_in": 8726400,
                "scope": "com.intuit.quickbooks.accounting",
            },
        )

    def _read(self, entity: str, entity_id: str) -> httpx.Response:
        record = self.store[entity].get(entity_id)
        if record is None:
            return self._fault(404, "610", f"Object Not Found: {entity} {entity_id}")
        return self._entity_response(entity, record)

    def _create(self, entity: str, body: dict[str, Any]) -> httpx.Response:
        if entity == "customer":
            name = body.get("DisplayName")
            for existing in self.store["customer"].values():
                if existing.get("DisplayName") == name and existing.get("Active", True):
                    return self._fault(400, "6240", "Duplicate Name Exists Error")
        new_id = self._next_id(entity)
        record = dict(body)
        record["Id"] = new_id
        record["SyncToken"] = "0"
        record.setdefault("Active", True)
        record.update(self._derived(entity, record))
        self.store[entity][new_id] = record
        return self._entity_response(entity, record)

    def _update(self, entity: str, body: dict[str, Any]) -> httpx.Response:
        entity_id = body["Id"]
        record = self.store[entity].get(entity_id)
        if record is None:
            return self._fault(404, "610", f"Object Not Found: {entity} {entity_id}")
        if str(body.get("SyncToken")) != str(record.get("SyncToken")):
            return self._fault(400, "5010", "Stale Object Error: SyncToken mismatch")
        sparse = bool(body.get("sparse"))
        updated = dict(record) if sparse else {"Id": entity_id}
        for key, value in body.items():
            if key in ("sparse", "SyncToken"):
                continue
            updated[key] = value
        updated["SyncToken"] = str(int(record["SyncToken"]) + 1)
        updated.update(self._derived(entity, updated))
        self.store[entity][entity_id] = updated
        return self._entity_response(entity, updated)

    def _delete(self, entity: str, body: dict[str, Any]) -> httpx.Response:
        entity_id = body.get("Id")
        record = self.store[entity].get(entity_id)
        if record is None:
            return self._fault(404, "610", f"Object Not Found: {entity} {entity_id}")
        if str(body.get("SyncToken")) != str(record.get("SyncToken")):
            return self._fault(400, "5010", "Stale Object Error: SyncToken mismatch")
        del self.store[entity][entity_id]
        return httpx.Response(
            200,
            json={ENTITY_KEYS[entity]: {"status": "Deleted", "domain": "QBO", "Id": entity_id}, "time": "2026-07-21T00:00:00-04:00"},
        )

    def _derived(self, entity: str, record: dict[str, Any]) -> dict[str, Any]:
        if entity in ("invoice", "payment"):
            total = record.get("TotalAmt")
            if total is None and record.get("Line"):
                total = sum(float(line.get("Amount", 0) or 0) for line in record["Line"])
            derived: dict[str, Any] = {}
            if total is not None:
                derived["TotalAmt"] = total
                if entity == "invoice":
                    derived["Balance"] = record.get("Balance", total)
            return derived
        return {}

    def _query(self, statement: str) -> httpx.Response:
        entity_match = re.search(r"from\s+(\w+)", statement, re.IGNORECASE)
        if not entity_match:
            return self._fault(400, "4000", "Malformed query")
        entity = entity_match.group(1).lower()
        rows = list(self.store[entity].values())
        rows = self._apply_where(entity, rows, statement)
        rows = self._apply_order(rows, statement)
        start = self._int_after(statement, "STARTPOSITION", 1)
        maxres = self._int_after(statement, "MAXRESULTS", 100)
        page = rows[start - 1 : start - 1 + maxres]
        return httpx.Response(
            200,
            json={
                "QueryResponse": {
                    ENTITY_KEYS[entity]: page,
                    "startPosition": start,
                    "maxResults": len(page),
                    "totalCount": len(rows),
                },
                "time": "2026-07-21T00:00:00-04:00",
            },
        )

    def _apply_where(self, entity: str, rows: list[dict[str, Any]], statement: str) -> list[dict[str, Any]]:
        where_match = re.search(r"where\s+(.*?)(?:\s+orderby|\s+startposition|\s+maxresults|$)", statement, re.IGNORECASE)
        if not where_match:
            return rows
        clause = where_match.group(1)
        conditions = re.split(r"\s+and\s+", clause, flags=re.IGNORECASE)
        for cond in conditions:
            rows = [r for r in rows if self._match(r, cond.strip())]
        return rows

    def _match(self, record: dict[str, Any], cond: str) -> bool:
        like = re.match(r"(\w+)\s+LIKE\s+'(.*)'", cond, re.IGNORECASE)
        if like:
            field, pattern = like.group(1), like.group(2)
            value = str(self._field(record, field) or "")
            return value.lower().startswith(pattern.rstrip("%").lower())
        comp = re.match(r"([\w.]+)\s*(>=|<=|=)\s*'?([^']*)'?", cond)
        if not comp:
            return True
        field, op, expected = comp.group(1), comp.group(2), comp.group(3)
        actual = self._field(record, field)
        if field.lower() == "active":
            return str(actual).lower() == expected.lower()
        actual_str = "" if actual is None else str(actual)
        if op == "=":
            return actual_str == expected
        if op == ">=":
            return actual_str >= expected
        if op == "<=":
            return actual_str <= expected
        return False

    def _field(self, record: dict[str, Any], field: str) -> Any:
        if field == "CustomerRef":
            return (record.get("CustomerRef") or {}).get("value")
        if field == "PrimaryEmailAddr":
            return (record.get("PrimaryEmailAddr") or {}).get("Address")
        return record.get(field)

    def _apply_order(self, rows: list[dict[str, Any]], statement: str) -> list[dict[str, Any]]:
        order = re.search(r"orderby\s+([\w.]+)\s*(desc|asc)?", statement, re.IGNORECASE)
        if not order:
            return rows
        field, direction = order.group(1), (order.group(2) or "asc").lower()
        key = field.split(".")[-1]

        def sort_key(record: dict[str, Any]) -> Any:
            value = record.get(key)
            if value is None and key == "LastUpdatedTime":
                value = (record.get("MetaData") or {}).get("LastUpdatedTime")
            return str(value or "")

        return sorted(rows, key=sort_key, reverse=direction == "desc")

    def _int_after(self, statement: str, keyword: str, default: int) -> int:
        match = re.search(rf"{keyword}\s+(\d+)", statement, re.IGNORECASE)
        return int(match.group(1)) if match else default

    def _entity_response(self, entity: str, record: dict[str, Any]) -> httpx.Response:
        return httpx.Response(200, json={ENTITY_KEYS[entity]: record, "time": "2026-07-21T00:00:00-04:00"})

    def _fault(self, status: int, code: str, message: str) -> httpx.Response:
        return httpx.Response(
            status,
            json={"Fault": {"Error": [{"code": code, "Message": message, "Detail": message}], "type": "ValidationFault"}, "time": "2026-07-21T00:00:00-04:00"},
        )
