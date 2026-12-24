import ast
import io
import re
import tokenize
from dataclasses import dataclass
from typing import cast, final, override

from pr_risk.config import Config
from pr_risk.globs import matches

URL = re.compile(r"""https?://[^\s"'<>)\]}]+""")
SQL = re.compile(
    r"^\s*(?:SELECT\b.+?\bFROM\b|INSERT\s+INTO\b|UPDATE\s+\S+\s+SET\b|DELETE\s+FROM\b"
    r"|CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX)\b|ALTER\s+TABLE\b|DROP\s+(?:TABLE|INDEX)\b"
    r"|TRUNCATE\b)",
    re.DOTALL,
)
SUPPRESSION = re.compile(r"#\s*(noqa|pyright:\s*ignore)", re.IGNORECASE)
METRIC_FACTORIES = frozenset(
    {"counter", "gauge", "histogram", "summary", "Counter", "Gauge", "Histogram", "Summary"}
)
PROCESS_CALLS = ("subprocess.", "os.system", "os.popen", "os.exec", "os.spawn")
WRITE_CALLS = frozenset({"write_text", "write_bytes"})
WRITE_MODE = re.compile(r"[wax+]")

RISK_TITLES = {
    "http_client_outside_upstream": "HTTP client outside `upstream/`",
    "sql_outside_persistence": "SQL outside `persistence/`",
    "outbound_url": "New outbound URL or host",
    "subprocess": "Runs a process",
    "dynamic_code": "`eval` or `exec`",
    "file_write": "Writes a file",
    "tool_added": "Tool added",
    "tool_removed": "Tool removed",
    "tool_not_read_only": "Tool with `readOnlyHint: false`",
    "new_dependency": "New dependency",
    "new_setting": "New settings field",
    "new_migration": "New migration",
    "new_metric": "New metric name",
    "new_suppression": "New `# noqa` or `# pyright: ignore`",
    "new_ignore_imports": "New `ignore_imports` entry",
    "unparseable": "Python file that does not parse",
}


@dataclass(frozen=True, slots=True)
class Risk:
    kind: str
    path: str
    line: int
    detail: str


def _dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _docstrings(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def _opens_for_writing(call: ast.Call) -> bool:
    if _dotted(call.func) not in {"open", "io.open"} and not (
        isinstance(call.func, ast.Attribute) and call.func.attr == "open"
    ):
        return False
    is_attribute = isinstance(call.func, ast.Attribute) and _dotted(call.func) not in {"io.open"}
    mode_index = 0 if is_attribute else 1
    candidates = [kw.value for kw in call.keywords if kw.arg == "mode"]
    if len(call.args) > mode_index:
        candidates.append(call.args[mode_index])
    return any(
        isinstance(mode, ast.Constant)
        and isinstance(mode.value, str)
        and WRITE_MODE.search(mode.value) is not None
        for mode in candidates
    )


def _is_settings_class(path: str, node: ast.ClassDef) -> bool:
    in_settings_module = path.endswith(("/settings.py", "_settings.py")) or "/settings/" in path
    return in_settings_module or any(_dotted(base).endswith("BaseSettings") for base in node.bases)


def _suppressions(source: str, added: frozenset[int]) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT and token.start[0] in added:
                match = SUPPRESSION.search(token.string)
                if match:
                    found.append((token.start[0], token.string.strip()))
    except tokenize.TokenError, IndentationError:
        return found
    return found


@final
class _Detector(ast.NodeVisitor):
    def __init__(
        self, path: str, added: frozenset[int], config: Config, docstrings: set[int]
    ) -> None:
        self.path: str = path
        self.added: frozenset[int] = added
        self.config: Config = config
        self.docstrings: set[int] = docstrings
        self.risks: list[Risk] = []
        self.is_code: bool = any(matches(path, p) for p in config.code_patterns)
        self.in_upstream: bool = config.http_client_home in f"/{path}"
        self.in_persistence: bool = config.sql_home in f"/{path}"

    def _add(self, kind: str, line: int, detail: str) -> None:
        self.risks.append(Risk(kind, self.path, line, detail))

    def _first_added(self, node: ast.expr) -> int | None:
        end = node.end_lineno or node.lineno
        return next((n for n in range(node.lineno, end + 1) if n in self.added), None)

    def _check_module(self, module: str, line: int) -> None:
        root = module.split(".")[0]
        if root in self.config.http_client_modules and not self.in_upstream:
            self._add("http_client_outside_upstream", line, f"imports `{root}`")
        if root in self.config.sql_modules and not self.in_persistence:
            self._add("sql_outside_persistence", line, f"imports `{root}`")
        if root == "subprocess":
            self._add("subprocess", line, "imports `subprocess`")

    @override
    def visit_Import(self, node: ast.Import) -> None:  # noqa: N802
        if self.is_code and node.lineno in self.added:
            for alias in node.names:
                self._check_module(alias.name, node.lineno)
        self.generic_visit(node)

    @override
    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:  # noqa: N802
        if self.is_code and node.lineno in self.added and node.module and node.level == 0:
            self._check_module(node.module, node.lineno)
        self.generic_visit(node)

    @override
    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
        if self.is_code and node.lineno in self.added:
            self._check_call(node)
        self.generic_visit(node)

    def _check_call(self, node: ast.Call) -> None:
        name = _dotted(node.func)
        if name.startswith(PROCESS_CALLS):
            self._add("subprocess", node.lineno, f"calls `{name}`")
        elif name in {"eval", "exec"}:
            self._add("dynamic_code", node.lineno, f"calls `{name}`")
        elif _opens_for_writing(node):
            self._add("file_write", node.lineno, "opens a file for writing")
        elif isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_CALLS:
            self._add("file_write", node.lineno, f"calls `{node.func.attr}`")
        factory = node.func.attr if isinstance(node.func, ast.Attribute) else name
        first = node.args[0] if node.args else None
        if (
            factory in METRIC_FACTORIES
            and isinstance(first, ast.Constant)
            and isinstance(first.value, str)
        ):
            self._add("new_metric", node.lineno, f"metric `{first.value}`")

    @override
    def visit_Constant(self, node: ast.Constant) -> None:  # noqa: N802
        if self.is_code and isinstance(node.value, str) and id(node) not in self.docstrings:
            line = self._first_added(node)
            if line is not None:
                self._check_string(node.value, line)

    def _check_string(self, value: str, line: int) -> None:
        for url in cast("list[str]", URL.findall(value)):
            self._add("outbound_url", line, f"`{url}`")
        if not self.in_persistence and SQL.match(value):
            self._add("sql_outside_persistence", line, "a raw SQL string")

    @override
    def visit_ClassDef(self, node: ast.ClassDef) -> None:  # noqa: N802
        if self.is_code and _is_settings_class(self.path, node):
            for statement in node.body:
                if (
                    isinstance(statement, ast.AnnAssign)
                    and isinstance(statement.target, ast.Name)
                    and statement.lineno in self.added
                    and not ast.unparse(statement.annotation).startswith("ClassVar")
                ):
                    self._add(
                        "new_setting", statement.lineno, f"`{node.name}.{statement.target.id}`"
                    )
        self.generic_visit(node)


def detect_python_risks(
    path: str, source: str, added: frozenset[int], config: Config
) -> list[Risk]:
    if any(matches(path, pattern) for pattern in config.generated_patterns):
        return []
    if not any(matches(path, pattern) for pattern in config.all_python_patterns):
        return []
    risks = [
        Risk("new_suppression", path, line, f"`{text}`")
        for line, text in _suppressions(source, added)
    ]
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        return [*risks, Risk("unparseable", path, error.lineno or 1, "could not be parsed")]
    detector = _Detector(path, added, config, _docstrings(tree))
    detector.visit(tree)
    return [*detector.risks, *risks]


def detect_new_migration(path: str, status: str) -> list[Risk]:
    is_migration = "/migrations/" in path and path.endswith(".py")
    is_scaffold = path.endswith(("/__init__.py", "/env.py"))
    if status == "A" and is_migration and not is_scaffold:
        return [Risk("new_migration", path, 1, "a new migration file")]
    return []
