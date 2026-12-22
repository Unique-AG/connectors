## Quick Start

**Option A: Nix (recommended)**

```bash
nix develop  # or: direnv allow (.envrc is committed)
```

Provides all required tools (Node.js 26, pnpm, terraform, kubectl, helm, etc.) with pinned versions. That includes `secretspec` and the 1Password CLI, which a service with a `secretspec.toml` uses to resolve its credentials (see `services/world-check-mcp/AGENTS.md`).

**Option B: Manual**

- Node.js 26
- pnpm (version in `package.json` `packageManager` field)

```bash
pnpm install
docker-compose up -d  # third-party dependencies
```

## Key Scripts

```bash
pnpm build            # build all
pnpm test             # unit tests
pnpm test:e2e         # e2e tests
pnpm style            # lint/format (Biome)
pnpm style:fix        # auto-fix
pnpm check-types      # type checking
pnpm check-all        # style + types + tests + syncpack
pnpm fix-all          # auto-fix style + syncpack
```

## Helm Chart Tests

Charts keep [helm-unittest](https://github.com/helm-unittest/helm-unittest) suites in a `tests/` directory. CI runs `helm lint . --strict` and `helm unittest .` in the chart directory, after `helm dependency update`. If the chart has a `ci-values.yaml` file, the lint command also gets `--values ci-values.yaml`.

To run the same commands on your machine, use Helm v3.19.0. This is the version that CI uses, and a newer version can report more problems. Install the plugin once with `helm plugin install https://github.com/helm-unittest/helm-unittest`. Then run the commands in the chart directory, as CI does.

CI validates the Helm chart and the Terraform modules of a service only when a file in `services/<service>/deploy` changes. It also validates them when a file in the `workflow` filter of `ci-services.yaml` or `ci-python.yaml` changes. A manual run validates them for all the services that you select. A change to a shared package or to `pnpm-lock.yaml` does not start this validation.

## Release Workflows

release-please opens one release pull request for each service. Merge it to start `[Release] Please`. The workflow handles each released service that has a Helm chart. It builds the image from the release tag and signs it. It also pushes the chart, scans the image, and publishes the docs in `services/<service>/docs` to Confluence.

If a release stops halfway, do not use "Re-run failed jobs" on the `release-please` job. That job finds no release the second time. Run `[Release] Manual Re-Run` instead. Start it from `main`, choose the service, and type the version without a leading v.

The re-run builds from the release tag. It reuses an image that exists only if the revision label of the image names the commit of that tag. Otherwise it stops. If only one registry has the image, it copies the image to the other registry. It never overwrites a released tag. It does not publish docs. Use it as a last resort.

To publish docs before a release, run `[Docs] Publish to Confluence` from `main` and choose the docs directory. Use it also when the docs job of a release failed.

To put `main` in QA before the next release, run `[Release] Dev Build`. Start it from `main` and choose the service. The run builds and signs the image `<release>-dev.<n>` from the latest commit of `main`. It builds no branch, no tag, and no pull request. It pushes no chart, starts no image scan, publishes no docs, and writes no build cache. It creates no release, and release-please does not see it. It tags the commit of `main` that it built as `dev-<service>@<release>-dev.<n>`, so that a Terraform pin can use that commit. A release of a service also starts a dev build.

The run moves the branch `dev/<service>/main`. ArgoCD in QA can follow this branch, so each dev build reaches the cluster without a new pin. The file `docs/ROLLING-DEV.md` explains the flow, the number `n`, the setup, and the edge cases. Use the `bump-service` skill to set the pin and to return to a release.

Do not point a prod cluster at a dev branch. Do not re-run a dev build. The run stops with an error. Start a new run.

The three manual workflows list the services in a dropdown. When you add a service, add it to `release-rerun.yaml` and to `release-dev.yaml`. Add it to `docs-confluence.yaml` if it has docs.

## Runners

Jobs run on `ubuntu-24.04`, not on `ubuntu-latest`. A change of the default image by GitHub cannot change a build.

Short jobs that need no Docker run on `ubuntu-slim`. This runner has one vCPU and stops a job after 15 minutes. It has no Docker daemon. GitHub gives it no version label, so GitHub can update its image.

Jobs that build images, scan images, or run Docker stay on `ubuntu-24.04`.

## Python Services

Services that carry a `pyproject.toml` (`services/office-365-mcp`, ...) sit outside the pnpm/turbo
workspace and are driven by [uv](https://docs.astral.sh/uv/). For each selected service, the
`[CI] Python` workflow runs `scripts/check-python-service.sh`, and you run the same script
locally:

```bash
pnpm install --frozen-lockfile          # once, from the repo root, for biome
bash scripts/check-python-service.sh services/<service>
```

In every Python service, `uv run poe ci` runs the same script, and `uv run poe` lists the task for
each check. Each shared package under `packages/` has the same task names, and its `ci` runs that
package's checks.

From the repository root, `uvx --from poethepoet==0.49.0 poe` lists the tasks that cover every
project under `packages/` and `services/` that has a `pyproject.toml`. The root is no uv project:
its `pyproject.toml` holds only these tasks, and it has no `uv.lock`.
Each project keeps its own `uv.lock` and `.venv`, so a new one needs no entry at the root:

- `poe install` runs `uv sync --locked` in every project. `scripts/worktree-up.sh` runs the same
  command in a new worktree, without poe, so setup that runs unattended installs only what the
  projects' locks pin by hash.
- `poe ci` runs `ci` in every project, and `poe ci services/<service> ...` in the ones named.
  `format`, `lint`, `lint-fix`, `fix`, `typecheck` and `test` run that task in every project. Each
  lists at the end the projects it failed in.
- `poe lock` runs `uv lock` in every project, for a change to a shared package's `pyproject.toml`
  that the projects using it by path have to pick up.

Do not `uv run` at the root. It creates a root `uv.lock` and `.venv`, and Zed starts basedpyright
in the outermost folder that has both a `pyproject.toml` and a `uv.lock`: with one at the root,
every project shares one server that knows none of them. Delete both if they appear.

#### Editors

Each editor type-checks a project with that project's own `[tool.basedpyright]` and `.venv`, the
same way CI does, as long as it runs one basedpyright per project:

- Zed: open the repository root. Zed starts basedpyright in the outermost folder that has both a
  `pyproject.toml` and a `uv.lock`, which is each project's own.
- VS Code and Cursor: open `connectors.code-workspace` (File > Open Workspace from File...). Each
  project is a folder of that workspace, and each folder gets its own basedpyright. A window
  opened on the repository root runs one for the whole repository, which knows no project.
- PyCharm 2026.2: open the repository root. Its Workspace mode, on by default, makes each folder
  with a `pyproject.toml` a project and sets its `.venv` as that project's interpreter.

A new project needs a line in the `folders` of `connectors.code-workspace`.

#### One version of each package

Every project resolves the same version of each package. A dependency pinned in several projects
is pinned to the same version in each, and the nightly dependency job bumps it in all
of them in one pull request. Nothing makes the locks agree on the rest: a bump of one package
changes one project at a time, and a project that has a package only through another package keeps
its version when a grouped bump passes it by. The `Report Python version drift` job of
`[CI] Python` lists the packages two locks resolve to different versions, as a warning, and never
fails, so it never holds up a dependency pull request. `poe drift` prints the same list.

To align them again, run `poe upgrade` from the root on a branch of its own. It runs
`uv lock --upgrade` in every project at once, which moves each to the newest versions its pins
allow, and then prints what still drifts. Raise the pin of a package that drifts because a project pins it lower, and
take a package that one project caps, such as `cachetools`, which `unique-toolkit` keeps below 6,
down to the capped version in the others with `uv lock --upgrade-package <name>==<version>` in
each. Run `poe ci` from the root and open a pull request.

It runs, in this order:

1. `uv sync --locked`
2. the generated-code drift checks, in a service that has a generator
3. `uv run ruff format --check .` and `uv run ruff check .`
4. `pnpm exec biome check .` and `uv run basedpyright`
5. in a service whose `pyproject.toml` names `mcp-architecture` or has `[tool.importlinter]`, one
   that keeps `packages/mcp-architecture/ARCHITECTURE.md`, `uv run lint-imports`, then
   `uv run poe architecture`. `ARCHITECTURE.md` lists what each enforces
6. `uv run pytest`

Every check runs even after one fails, and the run ends with the list of those that failed, so one
run shows all there is to fix. Each failure names the command that fixes it, such as
`uv run ruff format .`. In GitHub Actions each check is a collapsible group of the log, a failure
is an error annotation on the run, and a lint or type error is an annotation on its line. Each step
is a plain `uv run` command, so you can also run one alone from the service's folder.

Changes under `packages/mcp-openapi` run the same uv formatting, linting, type-checking,
and test sequence in that package. They also add its consuming services to the service matrix.
Directly changed Python services are included in the same matrix rather than being replaced by
the shared-package consumers. `packages/mcp-configs`, `packages/mcp-elicitation`,
`packages/mcp-observability`, `packages/mcp-architecture` and `packages/mcp-auth` work the same
way. `packages/mcp-elicitation` and `packages/mcp-auth` also run
for a change to `packages/mcp-configs`, which they depend on.
`packages/mcp-scaffold` also runs for a change to `packages/mcp-configs`,
`packages/mcp-observability`, `packages/mcp-architecture`, `packages/mcp-openapi` or
`packages/mcp-auth`, because the MCPs its tests generate use all five: `mcp-openapi` for an
OpenAPI upstream and `mcp-auth` for Zitadel sign-in. It runs as well for a change to a
file it registers a new MCP in by matching its text: `.gitcommitizen`,
`release-please-config.json`, `.github/workflows/release-rerun.yaml` and `pnpm-workspace.yaml`,
and for a change to the workflow files that list every service.

`ruff` owns `.py`. The biome step covers the JSON a Python service also ships, mostly its Helm
chart inputs, on the same terms as a TypeScript service. See `AGENTS.md` for what biome excludes.

biome arrives through `pnpm install --frozen-lockfile` rather than `npx`, so the binary that runs is
the one `pnpm-lock.yaml` pins. `--frozen-lockfile` also fails if `package.json` and the lockfile
disagree on the version, which a runtime `npx` fetch would silently ignore. It is the same
acquisition path the TypeScript CI uses, so there is one mechanism to understand rather than two.

No workflow caches the pnpm store with `actions/cache`. No workflow that installs packages runs on
`main`, so a store cache can never land on `refs/heads/main`, which means every PR misses on its
first job and then writes a 177 MB entry of its own. The repo's Actions cache already sits above its
10 GB limit, so those entries evict the `setup-uv` caches this same job depends on. A cold
`pnpm install` costs about 8s; the restore-plus-save round trip cost 13s and made things worse.
The Node workflow had the same cache until it was removed. It hit in 7 of 67 jobs and saved under one
second.

### Trap: basedpyright in a git worktree

`[tool.basedpyright]` pins `venvPath = "."` and `venv = ".venv"`, so basedpyright resolves imports
against `services/<service>/.venv` — the environment `uv sync` creates. A fresh `git worktree` has
no `.venv`, and basedpyright then resolves no third-party package. It does not fail; it reports
thousands of phantom `reportUnknown*` and `reportMissingImports` errors, which reads like the branch
is broken.

Run `uv sync` inside the worktree — that is what CI does, and it makes every command above work
unchanged. To reuse another checkout's environment instead, invoke its basedpyright and hand it that
environment:

```bash
OTHER=/path/to/other/checkout/services/<service>
"$OTHER/.venv/bin/basedpyright" --venvpath "$OTHER"
```

`--venvpath` names the directory that *contains* `.venv`, not `.venv` itself, and the command line
overrides the `pyproject.toml` value. Do not reach for `uv run` here: it syncs a `.venv` into the
worktree, which is the first option, not this one.

The config stays as it is on purpose. basedpyright performs no variable expansion on `venvPath`, so
there is no env-var-driven path to move it to, and deleting the setting would hand import resolution
to whichever `python` comes first on `PATH` — silently wrong when it picks the wrong one, which is a
poor trade for a local-only inconvenience.

## Contributing

1. `pnpm install`
2. `docker-compose up -d`
3. Make changes, run `pnpm check-all`
4. Open a PR — releases are automated via [release-please](https://github.com/googleapis/release-please)

The `[CI]` workflows, `[Security] Dependency Review`, and `[Security] Pinned Actions` do not run on a draft pull request. They start when you mark the pull request ready for review.

## Releases

Release-please owns every version. Two root settings in `release-please-config.json` exist only to
make a **new service's first release** come out right:

- `initial-version` — the version a service gets when it has no prior release. Seed a new service at
  `0.0.0` in `.release-please-manifest.json` (and in `pyproject.toml`/`package.json`, the Helm
  `version`/`appVersion`, and the image `tag`). Release-please treats `0.0.0` as "never released" and
  takes the first version straight from `initial-version`. Seeding `0.1.0` instead makes release-please
  read it as *already shipped* and propose `0.2.0`.
- `bootstrap-sha` — where the commit scan stops while any service is still unreleased. It points at
  `2f56700`, an **empty** commit (no files) that carries a repo-wide `BREAKING-CHANGE:` footer for the
  tag-format change. Release-please attributes file-less commits to *every* package, so without this
  boundary that footer lands in each new service's first changelog. It only takes effect while some
  service lacks a release, and is ignored once they all have one.

Do not move `bootstrap-sha` forward: it must stay **older** than every service's last release, or
services whose last release falls outside the scan window start re-listing already-released commits.
