<!-- mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00 -->
# Referrals MCP

@../../packages/mcp-architecture/ARCHITECTURE.md

This MCP keeps the architecture every Python MCP in this repo shares. Read
[`packages/mcp-architecture/ARCHITECTURE.md`](../../packages/mcp-architecture/ARCHITECTURE.md)
before you write code here: ruff, basedpyright and import-linter check most of it.

Its [Commands](../../packages/mcp-architecture/ARCHITECTURE.md#commands) install, check and
serve this MCP, with `referrals-mcp` for `<name>`.

## This MCP

Researches people in public sources through preconfigured Unique spaces: a due-diligence report on a person (`research_person`), and the referral network around them (`research_network`, `get_network`, `research_lead`). Every tool starts a job that `get_job` polls, or runs as an MCP task. A running job reports its progress (`JobProgress`: its stage, the space's process segments counted, never quoted, and the time run) through `ctx.report_progress`, which a task shows as its `statusMessage`, and onto the in-memory `ProgressBoard` that the progress view, `mcp/apps/progress.html`, linked to the four research tools, reads through `show_progress`, keyed by a hash of what the job is about. The model calls `show_progress` right after starting a research as a background task, since a host may open no view for a background call, as Claude's desktop app did not when tried. `show_network` shows a finished network as a map in an MCP App, `mcp/apps/network.html`, plain JS like `exp-tiingo-mcp`'s, ported from Remy's `RelationshipGraph` in the monorepo; keep it in step with that component. Every network result gets a `map_id`, whatever the client declares, and the tools tell the model never to draw a network itself.

- Upstream: unique-api inside the cluster, or through Unique's API gateway with an app key (`UPSTREAM_APP_ID`, `UPSTREAM_API_KEY`), at API version `2026-03-01`, through `mcp_openapi`'s `OperationClient` and the operations and models `uv run poe codegen` generates into `upstream/generated/` from `upstream/openapi.yml`, unique-api's spec trimmed to the four space operations and the content file route, which `upstream/content.py` declares by hand since the codegen refuses its binary response. Never call node-chat's old public API. `uv run poe refresh-spec <unique-api folder>` (`scripts/refresh_spec.py`) writes the spec, then `uv run poe codegen` the client; never edit either by hand. The client always sends `x-company-id` and `x-user-id`, the app key only when one is set, and never `x-service-id`, which the space routes refuse.
- Persistence: None. A job's id is its state, sealed with Fernet under a key derived from `MCP_AUTH_TOKEN_SIGNING_KEY` (`contexts/jobs/handles.py`), and the space's chat holds the run. MCP tasks are in memory, so the chart runs one replica.
- Auth: The MCP is its own OAuth server for one client registered by hand (no DCR, no sign-in page), in `mcp/auth/provider.py` and passed to `FastMCP(auth=...)`. The caller is a company, not a person. Its client id is plain config in the chart. Its client secret, and the `MCP_AUTH_TOKEN_SIGNING_KEY` its JWTs are signed with, come from the Terraform module in `deploy/terraform/azure/`, each optional, which rotates the ones it generates together. `/token` takes the client id and secret by Basic auth or in the form (`_BasicAuthInForm`); the MCP SDK alone takes one way per client. `MCP_AUTH_MODE=none` turns sign-in off, and `run_server` then keeps the server on loopback.
- Privacy: the tools' fields name real people. Never log them, the prompt, the report or the network answer, and never log an `UpstreamError`'s message, which quotes the start of the error body, which may echo them. `mcp-observability` drops exception messages from logs and spans; keep it that way.
