# Where each rule is configured

The MCP's `pyproject.toml` holds each tool's table, and the scaffold writes it. CI runs each tool
once, with that table, as for any other service. A table that loosens a shared rule is an
exception, and review decides whether it stays. An agent never makes that exception itself: it
tries every other fix first, and asks the user when none works.

- **ruff.** `[tool.ruff]` extends `mcp-architecture`'s `code_style.toml`. Add a rule there with
  `extend-select`. A `per-file-ignores` entry goes in this table rather than the shared file,
  since ruff reads a path there from the shared file's folder, where it matches nothing; like any
  other loosening, it is an exception for review. A `# noqa: <rule>` on the line that needs it,
  with the reason beside it, is fine, as Google's guide allows. A bare `# noqa` breaks the style
  (`PGH004`). A `# ruff: noqa` or `# ruff: disable` comment turns a rule off for the rest of the
  file, as a `per-file-ignores` entry would, so it is an exception for review too; only the
  codegen's output in `upstream/generated/` carries one.
- **basedpyright.** `[tool.basedpyright]` extends `type_check.json`. Make a report stricter there,
  never turn one down. The `executionEnvironments` entry the scaffold writes lets `tests/` use
  private names; it sits in the MCP's table because basedpyright reads a root in an extended file
  from that file's folder. Never run `basedpyright --writebaseline`, and never add a file-level
  `# pyright:` comment such as `# pyright: basic`: only `# pyright: ignore[<rule>]` on one line.
- **import-linter.** `[tool.importlinter]` holds the contracts every MCP keeps, as
  `mcp_architecture.render_importlinter` gives them. import-linter cannot extend a shared file,
  so the scaffold writes them in. A contract of the MCP's own is a difference to record as
  below. Never add an `ignore_imports` entry or an option such as `exclude_type_checking_imports`
  to make a change pass: move the code to the layer it belongs in.

`uv run poe architecture` fails when a table loosens a shared rule, and says which. It compares
the tables with the shared files, not with each other's text:

- `[tool.importlinter]` must equal `render_importlinter(package)` as parsed TOML, whatever order
  the contracts come in. The scaffold renders the same contracts whatever auth, persistence or
  upstream an MCP has, so an MCP's own contract is a difference too.
- `[tool.ruff]` must extend `code_style.toml` and add no `ignore`, `extend-ignore`,
  `per-file-ignores`, `extend-per-file-ignores`, `select`, `exclude` or `extend-exclude`, at the
  top or under `lint`, and no longer `line-length`.
- `[tool.basedpyright]` must extend `type_check.json`, keep `typeCheckingMode` `all`, list `src`
  and `tests` in `include` and add no `ignore` or `exclude`. No `report*` setting, in the table or
  an `executionEnvironments` entry, may sit below the shared file's. The `reportPrivateUsage`
  the scaffold writes for `tests` is the one exception.
- A `ruff.toml`, `.ruff.toml`, `pyrightconfig.json`, `.importlinter` or
  `.basedpyright/baseline.json` is a difference, since each takes the place of a table, and so is
  a `ruff.toml` in a folder below the MCP's.

When the line truly cannot comply and the user agrees, record the exception in the MCP's
`pyproject.toml`, so a new one is a diff for review. An agent never adds one on its own:

```toml
[[tool.mcp-architecture.allow]]
setting = "tool.ruff.lint.per-file-ignores"
value = "src/world_check_mcp/upstream/generated/vendor_responses.py: N815"
reason = "The generated models keep the vendor's camelCase field names, which N815 rejects."
```

`setting` and `value` are the two the failure prints, and the entry covers that difference only.
An entry that no difference needs any more fails too, so remove it with the setting it covered.

What ruff cannot check is left to review: import modules rather than names where the guide asks
it, keep functions short, and avoid the guide's power features.
