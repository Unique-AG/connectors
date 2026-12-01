"""The use cases of `docs/agent-use-cases.md`, run against a live server.

`tools` calls each case's tools directly and checks what they return, with no model involved.
`agent` asks each case's question to a headless agent connected to the server and grades the
run from its tool calls and answer, in code. The README's "Use-case evals" says how to run both.
"""
