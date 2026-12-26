"""Searches of the web through Unique's own web search, with its engines and crawlers."""

from referrals_mcp.contexts.searches.search_web import Crawler
from referrals_mcp.contexts.searches.search_web import SearchEngine
from referrals_mcp.contexts.searches.search_web import WebSearchError
from referrals_mcp.contexts.searches.search_web import WebSearches
from referrals_mcp.contexts.searches.search_web import WebSearchRequest
from referrals_mcp.contexts.searches.search_web import WebSearchResults
from referrals_mcp.contexts.searches.settings import WebSearchSettings

__all__ = [
    "Crawler",
    "SearchEngine",
    "WebSearchError",
    "WebSearchRequest",
    "WebSearchResults",
    "WebSearchSettings",
    "WebSearches",
]
