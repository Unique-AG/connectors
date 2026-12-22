"""The public Zefix API, which the zefix.ch website calls, the public SHAB API and the SHAB
archive, each through a client of its own.
"""

from swiss_registry_mcp.upstream.client import open_upstream
from swiss_registry_mcp.upstream.client import Upstream
from swiss_registry_mcp.upstream.http import UpstreamError
from swiss_registry_mcp.upstream.http import USER_AGENT
from swiss_registry_mcp.upstream.settings import ShabSettings
from swiss_registry_mcp.upstream.settings import UpstreamSettings
from swiss_registry_mcp.upstream.settings import ZefixSettings
from swiss_registry_mcp.upstream.shab import SHAB_MAX_ROWS
from swiss_registry_mcp.upstream.shab_models import Notice
from swiss_registry_mcp.upstream.shab_models import NoticeLanguage
from swiss_registry_mcp.upstream.shab_models import PublicationPage
from swiss_registry_mcp.upstream.zefix_models import Address
from swiss_registry_mcp.upstream.zefix_models import Firm
from swiss_registry_mcp.upstream.zefix_models import FirmRef
from swiss_registry_mcp.upstream.zefix_models import Language
from swiss_registry_mcp.upstream.zefix_models import SearchQuery

__all__ = [
    "Address",
    "Firm",
    "FirmRef",
    "Language",
    "Notice",
    "NoticeLanguage",
    "PublicationPage",
    "SearchQuery",
    "SHAB_MAX_ROWS",
    "ShabSettings",
    "Upstream",
    "UpstreamError",
    "UpstreamSettings",
    "USER_AGENT",
    "ZefixSettings",
    "open_upstream",
]
