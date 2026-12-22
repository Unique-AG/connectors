# Project Instructions

## PR titles

Before creating or updating a PR title, read `.gitcommitizen` to verify the scope matches all changed files. Use the most specific scope that covers every changed file: one service or package gives its name (e.g. `packages/logger` → `logger`), several services give `services`, several packages give `packages`, only dependency files (`package.json`, lock files, `pyproject.toml`, Dockerfiles, Terraform, workflow pins) give `deps`, `docs/**` and root `*.md` give `docs`, and `agentic/**`, `.claude/**` and `.cursor/**` give `agentic`. Use `main` only when no other scope covers every file. A title always needs a scope, because `main` matches every file.

## Environment
- Python services (any `services/*/pyproject.toml`) are driven by `uv`, not pnpm/turbo, and their
  commands live in `DEVELOP.md` under "Python Services". Read the git-worktree trap there before you
  believe a basedpyright run that reports thousands of errors: a worktree without a synced `.venv`
  resolves no import and invents every one of them.

## Code Comments
- Keep comments minimal - code should be self-explanatory
- Only add comments for complex algorithms, unexpected behavior, or non-obvious business logic
- Add JSDoc comments only for complex methods with multiple parameters or intricate logic
- Avoid obvious comments that just restate what the code does
- Prefer clear variable and function names over explanatory comments

## Code Style
- Write clean, readable code that minimizes the need for comments
- Use descriptive naming conventions
- Keep functions focused and single-purpose
- Avoid the use of `any`. Always use proper types or `unknown` with a type guard.
- When `any` is absolutely necessary (e.g., testing private methods, untyped third-party libraries), add a biome-ignore comment with explanation:
  ```typescript
  // biome-ignore lint/suspicious/noExplicitAny: Mock override private method
  vi.spyOn(service as any, 'validatePKCE').mockReturnValue(true);
  ```
- When writing code focus on consistency and follow DRY principles
- Add export only when what you are exporting is actually used in another file

### No argument mutation

Never mutate function arguments. Do not push into, assign to, or otherwise modify a value the caller passed in. Return new data instead of using out-parameters.

```ts
// Bad — mutates the caller's array via an out-parameter
function collectImageNodes(parent: ParentNode, out: Element[]): void {
  for (const child of parent.children) {
    out.push(child);
  }
}

// Good — returns its own result
function collectImageNodes(parent: ParentNode): Element[] {
  return parent.children.filter(isTag);
}
```

### Error assertions

Use `assert` from `node:assert` instead of `if` + `throw` for internal invariant checks.

```ts
// Bad
if (result.status === 'failed') {
  throw new Error(`Operation failed: ${result.error}`);
}

// Good
assert.ok(result.status !== 'failed', `Operation failed: ${result.error}`);
// or
assert.strictEqual(result.status, 'ok', `Operation failed: ${result.error}`);
```

This applies to internal preconditions, postconditions, and unreachable-state guards. Use regular `throw` only at system boundaries (user input, external API errors) where you need a specific error type or HTTP status code.

## Import Ordering
- Follow this import order:
  1. Node.js built-in modules (e.g., `import { createHmac } from 'node:crypto'`)
  2. External packages (e.g., `import { UnauthorizedException } from '@nestjs/common'`)
  3. Testing utilities (e.g., `import { TestBed } from '@suites/unit'`)
  4. Internal modules and types
- Group related imports together
- Order imports alphabetically within each group when practical

## Generated Files
- Don't create README files for generated code

## Base chart bumps

- Every chart in `services/*/deploy/helm-charts/` and the scaffold's skeleton chart,
  `packages/mcp-scaffold/src/mcp_scaffold/files/skeleton/deploy/helm-charts/mcp-skeleton/`, pin
  the same `base` version. Bump them in one pull request, or the next MCP the scaffold makes starts
  on the old `base`.
- Run `helm dependency update` in each service chart, then `scripts/render-values-schema.sh`.
- The script skips the skeleton. Copy a service chart's new `Chart.lock` over the skeleton's, since
  the dependency is the same, and regenerate its `values.schema.json` with the script's `jq` merge
  of the base schema and the skeleton's `values.additional.schema.json`.

## Agent Skills

- A skill a service serves to its own clients lives in that service's package, at
  `services/<svc>/src/<pkg>/skills/<name>/SKILL.md`, and is wired up with
  `SkillsDirectoryProvider`. Only `src/` reaches the wheel and therefore the runtime image, and
  the path resolves the same under `uv run` as it does installed, so one location serves both.
- `.claude-plugin/marketplace.json` is what makes `npx skills add Unique-AG/connectors` find
  them. Discovery walks known root containers only, so a skill outside one is invisible without
  an entry here. Add a plugin per service, pointing at the package directory.
- Name a skill for a Unique service `unique-<service>`. The installed directory is a flat
  namespace shared across every repo a user installs from, so the prefix prevents collisions.
  A skill about a third-party API keeps that vendor's name.
- A skill that is an internal build aid rather than something we ship needs
  `metadata.internal: true` in its frontmatter. This repo is public, and without it the skill is
  listed to anyone who runs the CLI. Set `INSTALL_INTERNAL_SKILLS=1` to see them.
- Frontmatter `name` must equal the directory name. The server names a skill after its directory
  while the CLI reads frontmatter, and the CLI falls back to the directory name in places, so the
  two only agree if you keep them identical. A test enforces this.
- A skill used while working on one server, and that the server does not serve to its clients,
  lives in `services/<svc>/agentic/skills/<name>/`. A skill that is not specific to one server
  lives in `agentic/skills/<name>/` at the repository root. Both still need
  `metadata.internal: true`. They are not Skills CLI discovery containers. `agentic/skill-management/setup.sh`
  installs them with the Skills CLI into gitignored `.claude/skills/`. Run
  `bash agentic/skill-management/update-skills.sh` to refresh that install without pulling. A new
  worktree runs `bash scripts/worktree-up.sh`, which installs dependencies and skills into that
  working tree. Cursor calls it from `.cursor/worktrees.json`, and Paseo calls it from `paseo.json`.
  `scripts/worktree-down.sh` is the shared teardown. The agents we use read `.claude/skills/`.
  Claude does not understand the `.agentic/skills` standard
  yet. Once it does, move these skills there and stop installing them into `.claude/skills/`.

## Observability (Python services)

- Every Python service sets up logging, tracing and metrics with `packages/mcp-observability`:
  `configure_observability` in `main`, `observability_mcp_middleware()` first in
  `FastMCP(middleware=[...])`, `observability_http_middleware()` first in the HTTP app's
  middleware, and `mount_ops_routes(mcp)`. Its README is the contract.
- Use the default lists. Build a list from the exported pieces only when an order of your own is
  load-bearing, and say why where you build it, as `office-365-mcp`'s `app.py` does.
- An MCP's own metric is a `MetricNamespace` metric; a duration uses `DURATION_BUCKETS`. Never
  label a metric with a value the caller or an upstream chooses, such as a URL, an id or a name.
- Never set up observability another way. The Observability step of
  `scripts/check-python-service.sh` fails on `unique_mcp.logging`, `unique_mcp.monitoring`,
  every `unique_toolkit.monitoring` import but its `memory` module, and OpenTelemetry's metrics
  SDK.

## Formatting

- `ruff` owns `.py`. `biome` owns everything else it can parse, in every service and package,
  whatever language the service is written in.
- `biome.json` excludes four categories and nothing else. A new service needs no new entry if it
  follows them:
  1. build and test output — `dist`, `coverage`
  2. tool caches and editor state — `.turbo`, `.pnpm-store`, `.venv`, `.zed`
  3. generated files — anything under `@generated`, anything named `*.generated.*`, `drizzle`,
     and a chart's `values.schema.json`
  4. paths owned by another toolchain — `.github` (yaml), `scripts` (Deno)
- Name a generated file `<name>.generated.<ext>` and biome ignores it without an edit to
  `biome.json`.
- A Python module cannot have a dot in its name, so generated Python goes in a package named
  `generated` instead, such as an MCP's `upstream/generated/`, which `mcp-openapi-codegen` writes.
- `html.parser.interpolation` is on, so a Jinja or Handlebars template parses and is checked
  rather than skipped. Helm templates are yaml and `.tpl`, which biome does not parse at all.

## Tests

### Test Implementation Guidelines

#### Test Naming
- When writing tests, avoid the word 'should' in the 'it' function name. Use present tense instead, e.g. instead of `it('should register a client')`, write `it('registers a client')`

#### Guidelines
- Follow the guidelines in https://www.betterspecs.org/ but adapted to what is possible with vitest.

#### Using @suites/unit TestBed
- When mocking module options with TestBed, use `.impl()` pattern instead of `.using()`:
  ```typescript
  const { unit, unitRef } = await TestBed.solitary(ServiceClass)
    .mock<OptionsType>(OPTIONS_TOKEN)
    .impl((stubFn) => ({ ...stubFn(), ...options }))
    .compile();
  ```

#### Testing Private Methods
- When testing private methods is necessary, use type casting with explanatory comment:
  ```typescript
  // biome-ignore lint/suspicious/noExplicitAny: Override private method to test cleanup
  const cleanup = (service as any).cleanupExpiredTokens.bind(service);
  ```

#### Test Data Setup
- Create complete mock objects with all required properties
- Extract common test data to variables for reuse
- Use descriptive names for mock data (e.g., `mockClient`, `mockSession`, `mockAuthCode`)

#### Assertions
- Be specific with assertions - check exact values and method calls
- Verify both positive and negative cases
- Test error conditions and edge cases
