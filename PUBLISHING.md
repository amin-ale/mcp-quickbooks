# Publishing (manual)

This repository ships registry metadata but **submits to nothing automatically**. Every step below is a deliberate human action.

Order matters: PyPI comes first, because the MCP registry verifies package ownership by reading the `mcp-name:` marker off the live PyPI description page, and that description is this README.

## 1. PyPI

The `<!-- mcp-name: io.github.amin-ale/mcp-quickbooks -->` marker in `README.md` must be in place **before** the package is uploaded, and it must match the `name` field in `server.json` exactly.

```bash
uv build
uv publish --token "$PYPI_TOKEN"
```

Then confirm the marker made it into the published description. It is an HTML comment, so the project page will not display it; check the raw description instead:

```bash
curl -s https://pypi.org/pypi/mcp-quickbooks/json | grep -c "mcp-name: io.github.amin-ale/mcp-quickbooks"
```

A count of 1 means the registry publish in step 3 will pass ownership verification; 0 means it will fail.

## 2. server.json

`server.json` targets the `2025-12-11` server schema. Constraints worth knowing before editing it: `title` and `description` are capped at 100 characters, `version` must be a plain semver string (ranges such as `^1.2.3` or `1.x` are rejected), and `name` takes exactly one slash.

Validate it against the live endpoint before touching the publisher CLI. The endpoint is unauthenticated and has no side effects:

```bash
curl -s -X POST https://registry.modelcontextprotocol.io/v0/validate \
  -H 'content-type: application/json' \
  --data-binary @server.json
```

A pass returns `{"valid": true, "issues": []}`. A failure returns HTTP 422 with per-field errors.

Keep `version` identical in `pyproject.toml` and `server.json`.

## 3. MCP registry (registry.modelcontextprotocol.io)

```bash
brew install mcp-publisher
mcp-publisher login github
mcp-publisher validate
mcp-publisher publish
```

`login github` runs a device-code flow: it prints a code to enter at https://github.com/login/device in a browser signed in as the account that owns the `io.github.<owner>` namespace. That GitHub login is the only namespace authorization mechanism; there is no separate registry account and no web upload form. The login token can expire mid-session, so a publish may need a fresh `login`.

Confirm the listing:

```bash
curl -s -G https://registry.modelcontextprotocol.io/v0.1/servers --data-urlencode search=quickbooks
```

**Published version metadata is immutable and there is no unpublish.** A mistake in the name, description, or package identifier is fixed only by publishing a new version, and the wrong one stays visible. `mcp-publisher status` can mark a version deprecated, which is not the same as removing it. Get steps 1 and 2 right the first time.

## 4. Other directories

Other MCP directories take manual submissions, each with its own form and review queue. None of them is driven from this repository.

## Pre-publish checklist

- [ ] `uv run pytest` is green
- [ ] `version` matches across `pyproject.toml` and `server.json`
- [ ] The `mcp-name:` marker in `README.md` matches `server.json`'s `name`
- [ ] `POST /v0/validate` returns `{"valid": true}`
- [ ] README badges and links point at the real repository
- [ ] `docker build -t mcp-quickbooks .` succeeds and the container answers `tools/list` with no credentials
- [ ] No secrets committed (`.env`, `.qbo_tokens.json` stay ignored)
