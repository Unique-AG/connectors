from fastmcp.apps import app_config_to_meta_dict
from fastmcp.apps import AppConfig
from fastmcp.apps import ResourceCSP

# One app follows a research and shows its network: the progress card can open the map in
# place when the model does not call show_network.
RESEARCH_VIEW_URI = "ui://referrals/research.html"
# A host may pass its fonts as @font-face rules that load from its own domain, such as this one.
_HOST_FONTS = "https://assets.claude.ai"


def tool_view_meta() -> dict[str, object]:
    """The `_meta` of a tool whose call opens the research view."""
    return {"ui": app_config_to_meta_dict(AppConfig(resource_uri=RESEARCH_VIEW_URI))}


def view_resource_meta() -> dict[str, object]:
    """The `_meta` of the research view itself: no host border, since it draws its own cards in
    the host's colours, and the host's fonts.
    """
    config = AppConfig(prefers_border=False, csp=ResourceCSP(resource_domains=[_HOST_FONTS]))
    return {"ui": app_config_to_meta_dict(config)}
