"""The full text of SEC filings since 2001, searched for words and phrases."""

from edgar_mcp.contexts.search.search_filings import search_filings
from edgar_mcp.contexts.search.search_filings import SearchFilingsResult
from edgar_mcp.contexts.search.search_filings import SearchUnavailableError

__all__ = ["SearchFilingsResult", "SearchUnavailableError", "search_filings"]
