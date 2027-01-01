from referrals_mcp.contexts.networks import build_request
from referrals_mcp.contexts.networks import NetworkSettings
from referrals_mcp.contexts.news.requests import news_fields
from referrals_mcp.contexts.news.requests import ResearchNews
from referrals_mcp.contexts.space_chat import Question


def ask_news(settings: NetworkSettings, request: ResearchNews) -> Question:
    """`request` as the network research space is asked it: one skill there takes every request."""
    return Question(
        space_id=settings.space_id,
        title="News research",
        text=build_request(settings.prompt, news_fields(request)),
        max_run_seconds=settings.max_run_seconds,
    )
