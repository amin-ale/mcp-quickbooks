from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fake_qbo import FakeQBO

from mcp_quickbooks.auth import AuthManager, OAuthClient, TokenSet, TokenStore
from mcp_quickbooks.client import QBOClient
from mcp_quickbooks.config import load_settings
from mcp_quickbooks.rate_limiter import RateLimiter
from mcp_quickbooks.server import build_server


class Clock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RecordingSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def sleeper() -> RecordingSleep:
    return RecordingSleep()


@pytest.fixture
def fake() -> FakeQBO:
    return FakeQBO()


@pytest.fixture
def settings(tmp_path, fake):
    return load_settings(
        client_id="test-client-id",
        client_secret="test-client-secret",
        realm_id=fake.realm_id,
        environment="sandbox",
        token_path=tmp_path / "tokens.json",
        requests_per_minute=100000,
        requests_per_second=100000,
        max_retries=4,
        backoff_base_seconds=0.01,
        backoff_max_seconds=0.05,
    )


@pytest.fixture
def auth(settings, fake, clock):
    store = TokenStore(settings.token_path)
    oauth = OAuthClient(settings, transport=fake.transport, clock=clock)
    manager = AuthManager(settings, store=store, oauth=oauth, clock=clock)
    manager.set_tokens(
        TokenSet(
            access_token=fake.access_token,
            refresh_token=fake.refresh_token,
            expires_at=clock() + 3600,
            refresh_expires_at=clock() + 8726400,
            realm_id=fake.realm_id,
            scope="com.intuit.quickbooks.accounting",
        )
    )
    return manager


@pytest.fixture
def client(settings, auth, fake, sleeper):
    limiter = RateLimiter(
        settings.requests_per_minute,
        settings.requests_per_second,
        clock=Clock(),
        sleep=sleeper,
    )
    return QBOClient(settings, auth, transport=fake.transport, rate_limiter=limiter, sleep=sleeper)


@pytest.fixture
def server(settings, client):
    return build_server(settings, client)
