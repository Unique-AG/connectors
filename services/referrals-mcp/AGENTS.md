<!-- mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00 -->
# Referrals MCP

@../../packages/mcp-architecture/ARCHITECTURE.md

This MCP keeps the architecture every Python MCP in this repo shares. Read
[`packages/mcp-architecture/ARCHITECTURE.md`](../../packages/mcp-architecture/ARCHITECTURE.md)
before you write code here: ruff, basedpyright and import-linter check most of it.

Its [Commands](../../packages/mcp-architecture/ARCHITECTURE.md#commands) install, check and
serve this MCP, with `referrals-mcp` for `<name>`.

## This MCP

Researches the referral network around a person in public sources through a preconfigured Unique
space. The [README](README.md) says how it works and why. A change keeps these rules:

- Only `show_progress` and `show_network` name the MCP App view; the research tools never do.
- No tool result carries the whole network: the map reads its people through
  `get_network_people` and `get_lead_details`.
- `mcp/apps/research.html` stays in step with Remy's `RelationshipGraph` in the monorepo.
- `upstream/openapi.yml` and `upstream/generated/` come from `uv run poe refresh-spec` and
  `uv run poe codegen`, never from a hand edit. Never call node-chat's old public API.
- Never log the people the tools name, the prompt, the network answer or an `UpstreamError`'s
  message.
- What one sign-in learns stays under its grant (`get_caller()`): the progress board's keys start
  with it. Never key per-caller state by what a job is about alone.
- Job and network ids carry the OAuth client's key (`get_client()`), and one opened under another
  client's key is unknown. Never log or return a client id, and never name a client or a pool
  user in a refusal.
- A tool never returns the space's own failure text, which may name people.
- Never log a client id, an account key, one of Stripe's ids, an amount or a balance, and never
  send Stripe a client id or an account key.
- `search_web` passes on only the names of the engine and the crawler. Never let a caller set the
  rest of their configs, which take an endpoint, headers and a proxy to call.
- A tool that costs credits is priced in `CREDITS_TOOL_COSTS` only; `CreditsMiddleware` charges it.
  One that runs as a background task gives its cost back through `refunded_when_failed`.
