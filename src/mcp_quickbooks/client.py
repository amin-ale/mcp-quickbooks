from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from .auth import AuthManager
from .config import Settings
from .errors import QBOError, RateLimitError, parse_fault
from .rate_limiter import RateLimiter

TRANSACTION_ENTITIES = {"invoice", "payment"}


def _retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


class QBOClient:
    def __init__(
        self,
        settings: Settings,
        auth: AuthManager,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        rate_limiter: RateLimiter | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.settings = settings
        self.auth = auth
        self._transport = transport
        self._sleep = sleep
        self._rate_limiter = rate_limiter or RateLimiter(
            settings.requests_per_minute,
            settings.requests_per_second,
            sleep=sleep,
        )

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self._transport, timeout=60.0)

    def _url(self, path: str) -> str:
        realm = self.auth.realm_id
        return f"{self.settings.api_base_url}/v3/company/{realm}/{path.lstrip('/')}"

    async def _backoff(self, attempt: int, retry_after: float | None) -> None:
        if retry_after is not None:
            delay = retry_after
        else:
            delay = min(
                self.settings.backoff_max_seconds,
                self.settings.backoff_base_seconds * (2 ** attempt),
            )
            delay += random.uniform(0, self.settings.backoff_base_seconds)
        await self._sleep(delay)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
    ) -> dict[str, Any]:
        query = {"minorversion": self.settings.minor_version}
        if params:
            query.update(params)

        refreshed = False
        attempt = 0
        while True:
            await self._rate_limiter.acquire()
            token = await self.auth.access_token()
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            }
            if json_body is not None:
                headers["Content-Type"] = "application/json"

            async with self._client() as client:
                response = await client.request(
                    method,
                    self._url(path),
                    params=query,
                    json=json_body,
                    headers=headers,
                )

            if response.status_code < 400:
                if not response.content:
                    return {}
                return response.json()

            body = _safe_json(response)

            if response.status_code == 401 and not refreshed:
                refreshed = True
                await self.auth.access_token(force_refresh=True)
                continue

            if response.status_code == 429:
                if attempt >= self.settings.max_retries:
                    raise RateLimitError(
                        "QuickBooks rate limit exceeded after retries",
                        retry_after=_retry_after_seconds(response),
                        raw=body,
                    )
                await self._backoff(attempt, _retry_after_seconds(response))
                attempt += 1
                continue

            error = parse_fault(response.status_code, body)
            if error.retryable and attempt < self.settings.max_retries:
                await self._backoff(attempt, _retry_after_seconds(response))
                attempt += 1
                continue
            raise error

    async def create(self, entity: str, payload: dict[str, Any]) -> dict[str, Any]:
        data = await self.request("POST", entity, json_body=payload)
        return _unwrap(data, entity)

    async def read(self, entity: str, entity_id: str) -> dict[str, Any]:
        data = await self.request("GET", f"{entity}/{entity_id}")
        return _unwrap(data, entity)

    async def update(self, entity: str, payload: dict[str, Any], *, sparse: bool = True) -> dict[str, Any]:
        if "Id" not in payload or "SyncToken" not in payload:
            raise QBOError(
                "Update requires both Id and SyncToken. Read the entity first to obtain the current SyncToken.",
                status=400,
                code="400",
            )
        body = dict(payload)
        if sparse:
            body["sparse"] = True
        data = await self.request("POST", entity, json_body=body)
        return _unwrap(data, entity)

    async def delete(self, entity: str, entity_id: str, sync_token: str) -> dict[str, Any]:
        key = entity.lower()
        if key not in TRANSACTION_ENTITIES:
            raise QBOError(
                f"QuickBooks does not support hard-deleting {entity}. Deactivate it instead by setting Active to false.",
                status=400,
                code="400",
            )
        data = await self.request(
            "POST",
            entity,
            params={"operation": "delete"},
            json_body={"Id": entity_id, "SyncToken": sync_token},
        )
        return _unwrap(data, entity)

    async def query(self, statement: str) -> dict[str, Any]:
        data = await self.request("GET", "query", params={"query": statement})
        return data.get("QueryResponse", {})

    async def company_info(self) -> dict[str, Any]:
        realm = self.auth.realm_id
        data = await self.request("GET", f"companyinfo/{realm}")
        return data.get("CompanyInfo", data)


def _safe_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return {"raw": response.text}


def _unwrap(data: dict[str, Any], entity: str) -> dict[str, Any]:
    for key in (entity, entity.capitalize(), entity.title()):
        if key in data:
            return data[key]
    return data
