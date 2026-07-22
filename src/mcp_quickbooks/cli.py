from __future__ import annotations

import argparse
import asyncio
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from .auth import AuthManager, OAuthClient, PKCEChallenge, TokenStore
from .config import Settings, load_settings
from .server import build_server

_CALLBACK_HTML = (
    "<html><body><h2>QuickBooks authorization complete.</h2>"
    "<p>You can close this tab and return to the terminal.</p></body></html>"
)


class _CallbackHandler(BaseHTTPRequestHandler):
    captured: dict[str, str] = {}

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        _CallbackHandler.captured = {k: v[0] for k, v in params.items()}
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(_CALLBACK_HTML.encode("utf-8"))

    def log_message(self, *args: object) -> None:
        return


def _wait_for_callback(settings: Settings) -> dict[str, str]:
    server = HTTPServer((settings.callback_host, settings.callback_port), _CallbackHandler)
    try:
        server.handle_request()
    finally:
        server.server_close()
    return _CallbackHandler.captured


async def _run_auth(settings: Settings) -> int:
    if not settings.client_id or not settings.client_secret:
        print("QBO_CLIENT_ID and QBO_CLIENT_SECRET must be set before authorizing.", file=sys.stderr)
        return 1

    challenge = PKCEChallenge.create()
    state = secrets.token_urlsafe(16)
    oauth = OAuthClient(settings)
    url = oauth.build_authorization_url(state=state, challenge=challenge)

    print("Opening the Intuit authorization page in your browser.")
    print("If it does not open, visit this URL manually:")
    print(url)
    webbrowser.open(url)

    captured = await asyncio.to_thread(_wait_for_callback, settings)
    if "error" in captured:
        print(f"Authorization denied: {captured.get('error')}", file=sys.stderr)
        return 1
    if captured.get("state") != state:
        print("State mismatch; aborting to avoid a CSRF replay.", file=sys.stderr)
        return 1

    code = captured.get("code")
    realm_id = captured.get("realmId", settings.realm_id)
    if not code:
        print("No authorization code was returned.", file=sys.stderr)
        return 1

    tokens = await oauth.exchange_code(code=code, verifier=challenge.verifier, realm_id=realm_id)
    store = TokenStore(settings.token_path)
    store.save(tokens)
    print(f"Authorized company realm {tokens.realm_id}. Tokens written to {settings.token_path}.")
    return 0


async def _run_status(settings: Settings) -> int:
    store = TokenStore(settings.token_path)
    tokens = store.load()
    if tokens is None:
        print("No tokens stored. Run `mcp-quickbooks auth` first.")
        return 1
    print(f"Realm: {tokens.realm_id}")
    print(f"Scope: {tokens.scope}")
    print(f"Access token expires at epoch {int(tokens.expires_at)}")
    print(f"Refresh token expires at epoch {int(tokens.refresh_expires_at)}")
    manager = AuthManager(settings, store=store)
    try:
        await manager.access_token()
        print("Access token is valid (refreshed if needed).")
        return 0
    except Exception as exc:
        print(f"Token check failed: {exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mcp-quickbooks", description="QuickBooks Online MCP server.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("stdio", help="Run the MCP server over stdio (for Claude Desktop and local clients).")
    http_parser = sub.add_parser("http", help="Run the MCP server over Streamable HTTP.")
    http_parser.add_argument("--host", default=None)
    http_parser.add_argument("--port", type=int, default=None)
    sub.add_parser("auth", help="Run the OAuth 2.1 authorization-code + PKCE flow and store tokens.")
    sub.add_parser("status", help="Show stored token status and verify refresh works.")

    args = parser.parse_args(argv)
    settings = load_settings()

    if args.command == "stdio":
        build_server(settings).run(transport="stdio")
        return 0
    if args.command == "http":
        if args.host:
            settings.http_host = args.host
        if args.port:
            settings.http_port = args.port
        build_server(settings).run(transport="streamable-http")
        return 0
    if args.command == "auth":
        return asyncio.run(_run_auth(settings))
    if args.command == "status":
        return asyncio.run(_run_status(settings))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
