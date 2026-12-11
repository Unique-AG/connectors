"""Writes `upstream/openapi.yml` from a built unique-api checkout.

unique-api only builds its spec at runtime, so this boots its compiled `AppModule` with Node, as
its `main.ts` does but without listening, and trims the spec to the operations this MCP calls.

It reads unique-api's local env from the `.env.cache` the uq stack writes, since unique-api checks
its config as it boots.

    cd <monorepo>/next/services/unique-api && pnpm build
    uv run poe refresh-spec <monorepo>/next/services/unique-api
    uv run poe codegen
"""

import copy
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import cast

import yaml

_TARGET = Path(__file__).parents[1] / "src/public_sources_mcp/upstream/openapi.yml"
_KEEP = {
    ("/space/chat", "post"),
    ("/space/message", "post"),
    ("/space/chat/{chatId}/messages", "get"),
    ("/space/chat/{chatId}", "delete"),
}
_SCHEMA_REF = "#/components/schemas/"
_HEADER = """\
# unique-api's spec, trimmed to the operations this MCP calls and the schemas they use. Written by
# `uv run poe refresh-spec`; never edit it by hand. Besides the trimming:
# - the operations' `security` is dropped: inside the cluster the API trusts x-company-id and
#   x-user-id instead;
# - CreateSpaceMessageRequestDto loses modelChoice and scopeRules, free-form fields this MCP never
#   sends, and MessageDto loses assessment, which it never reads;
# - take and skip are integers, as unique-api validates them, so they are sent without a fraction.
"""

_DUMP = """
const path = require('node:path');
const root = process.argv[1];
const load = (name) => require(path.join(root, name));
const { NestFactory } = load('node_modules/@nestjs/core');
const { DocumentBuilder, SwaggerModule } = load('node_modules/@nestjs/swagger');
const { AppModule } = load('dist/app.module');
const configure = load('dist/configure').default;
const { ApiVersions } = load('dist/api-versions.enum');
(async () => {
  const app = await NestFactory.create(AppModule, { logger: false, abortOnError: false });
  configure(app, { enableLogger: false });
  const config = new DocumentBuilder()
    .setOpenAPIVersion('3.0.0')
    .setTitle('Unique Public API')
    .setDescription('The Unique Public API for user and resource management')
    .setVersion(ApiVersions.VERSION_20260301)
    .build();
  const document = SwaggerModule.createDocument(app, config, {
    operationIdFactory: (controllerKey, methodKey) => `${controllerKey}_${methodKey}`,
  });
  await app.close();
  // Exit once the pipe has taken the whole document: exiting at once cuts it at 64 KB.
  process.stdout.write(JSON.stringify(document), () => process.exit(0));
})().catch((error) => { console.error(error); process.exit(1); });
"""

type Json = dict[str, object]


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: refresh_spec.py <unique-api folder>")
    root = Path(sys.argv[1]).resolve()
    dump = subprocess.run(
        ["node", "-e", _DUMP, str(root)],
        cwd=root,
        env=_environment(root),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if dump.returncode != 0:
        sys.exit(f"unique-api did not build its spec:\n{dump.stderr}")
    dumped = dump.stdout
    _ = _TARGET.write_text(
        _HEADER + yaml.safe_dump(trim(cast(Json, json.loads(dumped))), sort_keys=False)
    )


def trim(dumped: Json) -> Json:
    """A trimmed copy of `dumped`, which is left as it is."""
    spec = copy.deepcopy(dumped)
    paths: dict[str, Json] = {}
    for path, item in cast(dict[str, Json], spec["paths"]).items():
        for method, operation in cast(dict[str, Json], item).items():
            if (path, method) in _KEEP:
                kept = {key: value for key, value in operation.items() if key != "security"}
                paths.setdefault(path, {})[method] = kept
    assert sum(len(item) for item in paths.values()) == len(_KEEP), "an operation is missing"

    schemas = cast(dict[str, Json], cast(Json, spec["components"])["schemas"])
    _drop_properties(schemas["CreateSpaceMessageRequestDto"], ("modelChoice", "scopeRules"))
    _drop_properties(schemas["MessageDto"], ("assessment",))
    poll = cast(Json, paths["/space/chat/{chatId}/messages"]["get"])
    for parameter in cast(list[Json], poll["parameters"]):
        if parameter["name"] in ("take", "skip"):
            cast(Json, parameter["schema"])["type"] = "integer"

    used = _referenced(paths, schemas)
    return {
        "openapi": spec["openapi"],
        "info": spec["info"],
        "paths": paths,
        "components": {"schemas": {name: schemas[name] for name in sorted(used)}},
    }


def _drop_properties(schema: Json, names: tuple[str, ...]) -> None:
    """Deletes `names` from the properties of `schema`, a schema of the copy `trim` makes."""
    properties = cast(Json, schema["properties"])
    for name in names:
        del properties[name]


def _referenced(node: object, schemas: dict[str, Json]) -> set[str]:
    found: set[str] = set()
    pending = [node]
    while pending:
        current = pending.pop()
        if isinstance(current, dict):
            entries = cast(Json, current)
            ref = entries.get("$ref")
            if isinstance(ref, str) and ref.startswith(_SCHEMA_REF):
                name = ref.removeprefix(_SCHEMA_REF)
                if name not in found:
                    found.add(name)
                    pending.append(schemas[name])
            pending.extend(entries.values())
        elif isinstance(current, list):
            pending.extend(cast(list[object], current))
    return found


def _environment(root: Path) -> dict[str, str]:
    """The local stack's env of unique-api, which its modules read when they load. The Zitadel
    project is only checked to be set.
    """
    environment = dict(os.environ)
    for name in (".env.cache", ".env.local"):
        file = root / name
        if not file.exists():
            continue
        for line in file.read_text().splitlines():
            key, separator, value = line.partition("=")
            if separator and not key.lstrip().startswith("#"):
                _ = environment.setdefault(key.strip(), value.strip())
    _ = environment.setdefault("ZITADEL_PROJECT_ID", "spec-dump")
    return environment


if __name__ == "__main__":
    main()
