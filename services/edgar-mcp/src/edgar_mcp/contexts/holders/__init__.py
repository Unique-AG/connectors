"""Who holds more than 5% of a company: the latest Schedule 13D or 13G of each holder."""

from edgar_mcp.contexts.holders.get_beneficial_owners import get_beneficial_owners
from edgar_mcp.contexts.holders.models import GetBeneficialOwnersResult

__all__ = ["GetBeneficialOwnersResult", "get_beneficial_owners"]
