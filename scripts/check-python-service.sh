#!/usr/bin/env bash
# Every check the [CI] Python workflow runs on a service, in its order, so a run that passes here
# passes there. Usage: scripts/check-python-service.sh services/<service>
# biome comes from the repository's node_modules: run `pnpm install` once first.
#
# Every check runs even after one fails, so one run lists all there is to fix. Each failure names
# the command that fixes it. In GitHub Actions, each check is a collapsible group of the log and a
# failure is an error annotation on the run.
set -uo pipefail

cd "${1:?usage: $0 <service-dir>}" || exit 1

failed=()

in_github_actions() {
  [ -n "${GITHUB_ACTIONS:-}" ]
}

# check <name> <how to fix it> <command...>
check() {
  local name=$1 fix=$2
  shift 2
  if in_github_actions; then
    echo "::group::$name"
  else
    echo "==> $name: $*"
  fi
  local status=0
  "$@" || status=$?
  if in_github_actions; then
    echo "::endgroup::"
  fi
  if [ "$status" -ne 0 ]; then
    failed+=("$name")
    if in_github_actions; then
      echo "::error title=$name failed::$fix"
    else
      echo "!! $name failed. $fix" >&2
    fi
  fi
}

check "Install" "Run \`uv lock\` and commit uv.lock." uv sync --locked
if [ ${#failed[@]} -ne 0 ]; then
  exit 1
fi

if [ -f scripts/render-terraform-registry.py ]; then
  check "Terraform registry" \
    "Run \`uv run python scripts/render-terraform-registry.py\` and commit the result." \
    uv run python scripts/render-terraform-registry.py --check
fi

# A service with [tool.mcp-openapi], or [tool.mcp-openapi.specs.<name>] tables, commits the code
# generated from its vendored specs.
if grep -qE '^\[tool\.mcp-openapi(\]|\.)' pyproject.toml; then
  check "OpenAPI codegen" \
    "Run \`uv run mcp-openapi-codegen\` and commit the result. Never edit the generated files." \
    uv run mcp-openapi-codegen --check
fi

# A scaffolded MCP. Matching [tool.importlinter] too means dropping only the dependency fails
# below instead of skipping.
if grep -qE 'mcp-architecture|^\[tool\.importlinter\]' pyproject.toml; then
  mcp=true
else
  mcp=false
fi

check "Format" "Run \`uv run ruff format .\`." uv run ruff format --check .
check "Lint" "Run \`uv run ruff check --fix .\`, then fix by hand what it lists." \
  uv run ruff check .
check "Biome" "Run \`pnpm exec biome check --write .\`." \
  pnpm exec biome check . --no-errors-on-unmatched
check "Types" "Fix what \`uv run basedpyright\` lists. Never turn a report down." \
  uv run basedpyright

# One way to observe a service: logging, tracing and metrics come from mcp_observability. The
# memory trimmer, unique_toolkit.monitoring.memory, and the OpenTelemetry API stay allowed; every
# other unique_toolkit.monitoring import fails, its top level included. Both `import a.b` and
# `from a import b` are matched; an import split over lines is not.
other_modules='unique_mcp\.(logging|monitoring)|unique_toolkit\.monitoring|opentelemetry\.exporter\.prometheus|opentelemetry\.sdk\.metrics'
other_names='unique_mcp[[:space:]]+import.*[^[:alnum:]_](logging|monitoring)|unique_toolkit[[:space:]]+import.*[^[:alnum:]_.]monitoring|opentelemetry\.sdk[[:space:]]+import.*[^[:alnum:]_]metrics|opentelemetry\.exporter[[:space:]]+import.*[^[:alnum:]_]prometheus'
other_observability="^[[:space:]]*((from|import)[[:space:]]+($other_modules)|from[[:space:]]+($other_names))([^[:alnum:]_]|\$)"
# Matched against grep's `path:line:` output, so a line that imports the memory module alone, with
# no second statement after a `;`.
memory_trimmer="^[^:]+:[0-9]+:[[:space:]]*(import[[:space:]]+unique_toolkit\.monitoring\.memory([[:space:]]+as[[:space:]]+[[:alnum:]_]+)?|from[[:space:]]+unique_toolkit\.monitoring\.memory[[:space:]]+import[[:space:]][^;#]*|from[[:space:]]+unique_toolkit\.monitoring[[:space:]]+import[[:space:]]+\(?[[:space:]]*memory([[:space:]]+as[[:space:]]+[[:alnum:]_]+)?[[:space:]]*,?[[:space:]]*\)?)[[:space:]]*(#.*)?\$"
check "Observability" \
  "Set up logging, tracing and metrics with mcp_observability (configure_observability, the default middleware lists, MetricNamespace) instead of the import named above." \
  bash -c "! grep -rnE --include='*.py' '$other_observability' src | grep -vE '$memory_trimmer'"

# One way to read the database URL: mcp_configs.PostgresSettings. A `database_url` or `db_url`
# settings field counts, since it reads the variable of that name.
own_database_url="PostgresDsn|[\"'](DATABASE_URL|DB_URL)[\"']|^[[:space:]]+(database_url|db_url|DATABASE_URL|DB_URL)[[:space:]]*:.*[^,[:space:]][[:space:]]*\$"
if [[ $PWD == */services/* ]]; then
  check "Database URL" \
    "Read the database URL with mcp_configs.PostgresSettings instead of the line named above." \
    bash -c '! grep -rnE --include="*.py" "$1" src' _ "$own_database_url"
fi

if $mcp; then
  check "Imports" \
    "Move the import named above to the layer or top level ARCHITECTURE.md gives it. Never loosen a contract." \
    uv run lint-imports
  check "Architecture" \
    "Fix what \`uv run poe architecture\` lists. If only the tool surface changed and you meant it, run \`uv run poe surface\`." \
    uv run poe architecture
else
  echo "==> Imports and Architecture: skipped, pyproject.toml names neither mcp-architecture nor [tool.importlinter]"
fi

check "Tests" "Fix the failing tests." uv run pytest

if [ ${#failed[@]} -ne 0 ]; then
  echo "Failed: ${failed[*]}" >&2
  exit 1
fi
echo "Every check passed."
