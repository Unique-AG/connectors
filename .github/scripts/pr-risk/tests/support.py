from dataclasses import dataclass, field

from pr_risk.diff import ChangedFile

SERVICE = "services/demo-mcp"
PACKAGE_DIR = f"{SERVICE}/src/demo_mcp"
PYPROJECT = f"{SERVICE}/pyproject.toml"


@dataclass
class FakeRevisions:
    head_files: dict[str, str] = field(default_factory=dict[str, str])
    base_files: dict[str, str] = field(default_factory=dict[str, str])

    def head(self, path: str) -> str | None:
        return self.head_files.get(path)

    def base(self, path: str) -> str | None:
        return self.base_files.get(path)


def changed(
    path: str, *, added: int = 1, deleted: int = 0, status: str = "M", lines: set[int] | None = None
) -> ChangedFile:
    added_lines = lines if lines is not None else set(range(1, added + 1))
    return ChangedFile(path, status, frozenset(added_lines), added, deleted)


def python_service() -> FakeRevisions:
    return FakeRevisions(head_files={PYPROJECT: "[project]\nname = 'demo-mcp'\n"})
