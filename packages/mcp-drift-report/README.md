# mcp-drift-report

The daily report of what moved in the Python MCPs under `services/`, run by
`.github/workflows/architecture-drift-report.yaml`.

```bash
cd packages/mcp-drift-report
uv run drift-report --root ../.. --previous snapshot.json --snapshot snapshot.json
```

It measures every MCP with `mcp_architecture.budget.measure`, the budget's own function, so the
report and `poe architecture` never disagree. It also counts, per MCP, the commits of
`packages/mcp-scaffold` since each `# mcp-scaffold-commit: <sha>` stamp. An MCP with no stamp is
not covered.

`--previous` is the snapshot a run wrote the day before. A missing or unreadable one makes the run
a baseline. `--snapshot` writes today's. `--report` writes the Markdown, to stdout if omitted.
Rendering the report and sending it are separate: the script never posts anywhere.

The report says only what moved: a number above its default threshold that grew or shrank, a
module that crossed one, a raised budget, a new suppression, a change in scaffold lag. On a day
when nothing moved it is one line. It also lists up to five pull requests merged in the last day
whose every file is low risk by path (`pull_requests.LOW_RISK`), as candidates for a spot audit;
`--pull-requests <json>` reads them from a file and `--no-pull-requests` skips them.
