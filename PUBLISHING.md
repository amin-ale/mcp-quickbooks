# Publishing (manual)

This repository ships registry metadata but **submits to nothing automatically**. Each step below is a deliberate human action.

## 1. PyPI

```bash
uv build
uv publish            # requires a PyPI token in the environment
```

Bump `version` in `pyproject.toml` and `server.json` together before publishing.

## 2. MCP registry (registry.modelcontextprotocol.io)

1. Replace `OWNER` in `server.json` with the real GitHub owner and confirm the `name` namespace (`io.github.<owner>/mcp-quickbooks`) matches the repository owner.
2. Install the registry publisher CLI and authenticate with GitHub.
3. Validate and publish:

   ```bash
   mcp-publisher validate server.json
   mcp-publisher publish server.json
   ```

## 3. Smithery

1. Push the repository to GitHub with `smithery.yaml` at the root.
2. Connect the repository at https://smithery.ai and trigger a build.

## 4. Other directories

Glama, PulseMCP, and mcp.so index public GitHub repositories automatically once the repo is public and tagged; no submission payload is required beyond an accurate README and `server.json`.

## Pre-publish checklist

- [ ] `uv run pytest` is green
- [ ] `version` matches across `pyproject.toml` and `server.json`
- [ ] `OWNER` placeholders replaced with the real owner
- [ ] README badges point at the real repository
- [ ] No secrets committed (`.env`, `.qbo_tokens.json` stay ignored)
