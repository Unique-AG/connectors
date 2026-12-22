import argparse
import os
import sys
import tomllib
import warnings
from collections import Counter
from importlib import import_module
from pathlib import Path
from typing import ClassVar, Self, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mcp_openapi.codegen import (
    DroppedDiscriminatorWarning,
    generate_operations,
    generate_request_models,
    generate_response_models,
)
from mcp_openapi.vendoring import refresh_spec, stale_outputs


def _kebab(name: str) -> str:
    return name.replace("_", "-")


class CodegenConfig(BaseModel):
    """The `[tool.mcp-openapi]` table. Paths are relative to the pyproject.toml.

    `operation_ids`, `response_operation_ids` and `fields` are either written out or a
    `"module:NAME"` reference to a value in code. `spec_source` is where the vendored `spec` is
    fetched again from by `--refresh-spec`: a URL, or a path.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(
        extra="forbid", alias_generator=_kebab, populate_by_name=True
    )

    spec: Path | None = None
    spec_url: str | None = None
    spec_source: str | None = None
    operation_ids: list[str]
    response_operation_ids: list[str] | None = None
    fields: dict[str, tuple[str, ...]] = {}
    allow_extra_fields: bool = False
    snake_case_fields: bool = True
    operation_module: str
    models_module: str
    models_output: Path
    requests_module: str | None = None
    requests_output: Path | None = None
    operations_output: Path

    @field_validator("operation_ids", "response_operation_ids", "fields", mode="before")
    @classmethod
    def _import_reference(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        module, separator, name = value.partition(":")
        if not separator:
            raise ValueError(f'expected "module:NAME", got {value!r}')
        return cast(object, getattr(import_module(module), name))

    @model_validator(mode="after")
    def _requests_module_and_output_together(self) -> Self:
        if (self.requests_module is None) != (self.requests_output is None):
            raise ValueError("requests-module and requests-output go together")
        return self

    @model_validator(mode="after")
    def _source_of_a_vendored_spec(self) -> Self:
        if self.spec_source is not None and self.spec is None:
            raise ValueError("spec-source refreshes a vendored spec, so it needs spec")
        return self

    @property
    def outputs(self) -> list[Path]:
        requests = [self.requests_output] if self.requests_output else []
        return [self.models_output, *requests, self.operations_output]


class CodegenProject(BaseModel):
    """`[tool.mcp-openapi]`: one spec in the table itself, or several in named
    `[tool.mcp-openapi.specs.<name>]` tables that each take the keys of the one-spec form. Each
    spec generates its own modules, so specs that share operationIds or schema names, or one spec
    at two versions, sit side by side.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    specs: dict[str, CodegenConfig] = Field(min_length=1)
    """By name, or the one spec of the one-spec form under `""`."""

    @classmethod
    def from_table(cls, table: dict[str, object]) -> Self:
        if "specs" not in table:
            return cls(specs={"": CodegenConfig.model_validate(table)})
        project = cls.model_validate(table)
        if not project.named:
            raise ValueError("every spec in [tool.mcp-openapi.specs] needs a name")
        return project

    @property
    def named(self) -> bool:
        return "" not in self.specs

    @model_validator(mode="after")
    def _own_outputs_and_modules(self) -> Self:
        # macOS and Windows file systems ignore case by default, so `Models.py` overwrites
        # `models.py`.
        outputs = Counter(
            os.path.normpath(path).casefold()
            for config in self.specs.values()
            for path in config.outputs
        )
        modules = Counter(
            module
            for config in self.specs.values()
            for module in (config.models_module, config.requests_module)
            if module is not None
        )
        repeated = sorted(name for name, count in (outputs + modules).items() if count > 1)
        if repeated:
            raise ValueError(
                f"each output and module needs a name of its own, repeated: {repeated}"
            )
        return self


# What a bare `--refresh-spec` stands for: every spec with a spec-source.
_EVERY_SPEC = ""


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Generate response and request models and Operation constants from [tool.mcp-openapi]."
        )
    )
    parser.add_argument(
        "project", nargs="?", type=Path, default=Path(), help="folder of the pyproject.toml"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="fail if the generated files are not what the spec and the table generate",
    )
    mode.add_argument(
        "--refresh-spec",
        nargs="?",
        const=_EVERY_SPEC,
        metavar="NAME",
        help=(
            "fetch the spec again from spec-source, then regenerate: the spec NAME of "
            "[tool.mcp-openapi.specs], or every spec with a spec-source"
        ),
    )
    arguments = parser.parse_args(argv)
    root = cast(Path, arguments.project)
    pyproject = root / "pyproject.toml"
    tool = cast(
        dict[str, object], tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {})
    )
    if "mcp-openapi" not in tool:
        parser.error(f"{pyproject} has no [tool.mcp-openapi] table")
    table = cast(dict[str, object], tool["mcp-openapi"])
    project = CodegenProject.from_table(table)

    refresh = cast(str | None, arguments.refresh_spec)
    if refresh is not None:
        _refresh(parser, root, project, refresh)
    if cast(bool, arguments.check):
        outputs = [root / path for config in project.specs.values() for path in config.outputs]
        stale = stale_outputs(outputs, lambda: _generate_all(root, project))
        if stale:
            print("\n\n".join([*stale, "Run `uv run mcp-openapi-codegen` and commit the result."]))
            sys.exit(1)
        return
    _generate_all(root, project)


def _refresh(
    parser: argparse.ArgumentParser, root: Path, project: CodegenProject, name: str
) -> None:
    if name != _EVERY_SPEC and name not in project.specs:
        missing = f"[tool.mcp-openapi.specs] has no spec {name!r}"
        parser.error(f"--refresh-spec: {missing}; put the project folder before the flag")
    chosen = project.specs if name == _EVERY_SPEC else {name: project.specs[name]}
    refreshable = {
        spec_name: (config.spec, config.spec_source)
        for spec_name, config in chosen.items()
        if config.spec is not None and config.spec_source is not None
    }
    if not refreshable:
        named = f"[tool.mcp-openapi.specs.{name or '<name>'}]"
        where = named if project.named else "[tool.mcp-openapi]"
        parser.error(f"--refresh-spec needs spec and spec-source in {where}")
    for spec_name in chosen:
        if spec_name not in refreshable:
            print(f"{spec_name}: no spec-source, so not refreshed")
            continue
        spec, source = refreshable[spec_name]
        is_url = source.startswith(("http://", "https://"))
        changes = refresh_spec(spec=root / spec, source=source if is_url else root / source)
        summary = (
            "\n".join(["operationIds changed:", *changes]) if changes else "No operationId changed."
        )
        print(f"{spec_name}: {summary}" if spec_name else summary)


def _generate_all(root: Path, project: CodegenProject) -> None:
    for name, config in project.specs.items():
        _generate(root, config, f"{name}: " if name else "")


def _generate(root: Path, config: CodegenConfig, label: str) -> None:
    spec_path = root / config.spec if config.spec else None
    response_models = generate_response_models(
        spec_path=spec_path,
        spec_url=config.spec_url,
        # Each Operation constant imports its operation's response model.
        operation_ids=list(
            dict.fromkeys([*(config.response_operation_ids or []), *config.operation_ids])
        ),
        fields=config.fields,
        allow_extra_fields=config.allow_extra_fields,
        snake_case_fields=config.snake_case_fields,
        output=root / config.models_output,
    )
    if config.requests_output is not None:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", DroppedDiscriminatorWarning)
            untyped = generate_request_models(
                spec_path=spec_path,
                spec_url=config.spec_url,
                operation_ids=config.operation_ids,
                output=root / config.requests_output,
            )
        for operation_id, reason in untyped.items():
            untyped_call = "has no request model, so only call_untyped calls it"
            print(f"{label}{operation_id} {untyped_call}: {reason}")
        dropped: dict[str, None] = {}
        for warning in caught:
            if issubclass(warning.category, DroppedDiscriminatorWarning):
                dropped[str(warning.message)] = None
            else:
                warnings.showwarning(
                    warning.message, warning.category, warning.filename, warning.lineno
                )
        for message in dropped:
            print(f"{label}{message}")
    generate_operations(
        spec_path=spec_path,
        spec_url=config.spec_url,
        operation_ids=config.operation_ids,
        operation_module=config.operation_module,
        models_module=config.models_module,
        response_models=response_models,
        requests_module=config.requests_module,
        output=root / config.operations_output,
    )


if __name__ == "__main__":
    main()
