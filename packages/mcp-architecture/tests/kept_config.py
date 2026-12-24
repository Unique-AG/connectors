from mcp_architecture import render_importlinter
from mcp_architecture.config_guard import PYRIGHT_EXTENDS, RUFF_EXTEND

SCAFFOLDED_TOOLS = (
    f'[tool.ruff]\nextend = "{RUFF_EXTEND}"\n\n'
    "[tool.basedpyright]\n"
    f'extends = "{PYRIGHT_EXTENDS}"\n'
    'include = ["src", "tests"]\n'
    'executionEnvironments = [{ root = "tests", extraPaths = ["."], reportPrivateUsage = false }]\n'
)


def kept_pyproject(package: str, extra: str = "") -> str:
    """The `pyproject.toml` of an MCP that keeps every shared configuration."""
    return (
        f'[project]\nname = "{package.replace("_", "-")}"\n\n{SCAFFOLDED_TOOLS}\n'
        f"{render_importlinter(package)}{extra}"
    )
