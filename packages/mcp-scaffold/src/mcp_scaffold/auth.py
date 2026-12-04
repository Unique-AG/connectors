"""`--auth`: the sign-in, written into the layers it touches. The MCP owns the code, as it owns
the rest of what the scaffold writes."""

import shutil
from pathlib import Path

from mcp_scaffold.options import Options, Persistence
from mcp_scaffold.skeleton import LAYERS, PACKAGE, copy_root_files


def write_auth(options: Options, target: Path) -> None:
    package = target / "src" / PACKAGE
    if options.credentials:
        for layer in ["mcp", "persistence", "shared", "upstream"]:
            shutil.copytree(LAYERS / "auth" / layer, package / layer, dirs_exist_ok=True)
        copy_root_files("auth", target)
    elif options.zitadel:
        shutil.copytree(LAYERS / "zitadel" / "mcp", package / "mcp", dirs_exist_ok=True)
        if Persistence.POSTGRES in options.persistence:
            shutil.copy(
                LAYERS / "zitadel" / "persistence" / "sign_in.py",
                package / "persistence" / "sign_in.py",
            )
        copy_root_files("zitadel", target)
