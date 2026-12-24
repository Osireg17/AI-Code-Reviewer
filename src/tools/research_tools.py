"""Guarded access to the search-only research agent."""

import asyncio
import logging
from collections.abc import Sequence
from typing import cast
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic_ai import RunContext
from pydantic_ai.messages import ModelMessage, NativeToolCallPart, NativeToolReturnPart
from pydantic_ai.usage import UsageLimits

from src.agents.research_agent import research_agent
from src.config.settings import settings
from src.models.dependencies import ReviewDependencies

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 300
LOOKUP_TIMEOUT_SECONDS = 90


def _unavailable(reason: str) -> str:
    return f"Research unavailable: {reason}. Continue the review without it."


def _normalise_url(url: str) -> str:
    """Drop differences that do not change which page a URL points to."""
    parts = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k != "utm_source"])
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), query, ""))


def _log_searches(messages: Sequence[ModelMessage]) -> set[str]:
    """Log what the research agent searched and return the pages it retrieved."""
    retrieved: set[str] = set()
    searches = 0
    for message in messages:
        for part in message.parts:
            if isinstance(part, NativeToolCallPart) and part.tool_name == "web_search":
                action = part.args_as_dict()
                searches += action.get("type") == "search"
                logger.info(
                    "Research action=%s queries=%s url=%s pattern=%s",
                    action.get("type"),
                    action.get("queries") or action.get("query"),
                    action.get("url"),
                    action.get("pattern"),
                )
                if action.get("url"):
                    retrieved.add(_normalise_url(action["url"]))
            elif (
                isinstance(part, NativeToolReturnPart)
                and part.tool_name == "web_search"
            ):
                content = cast(dict, part.content)
                for source in content.get("sources") or []:
                    if source.get("url"):
                        retrieved.add(_normalise_url(source["url"]))
    logger.info("Research searches made: %d", searches)
    return retrieved


async def research_docs(ctx: RunContext[ReviewDependencies], question: str) -> str:
    """Answer a documentation question through the research agent.

    Applies the length limit, the per-review cap and the cache, and never
    raises: an exception here would make the whole review be retried.

    Args:
        ctx: Run context with ReviewDependencies
        question: One line, at most MAX_QUESTION_CHARS characters

    Returns:
        The answer with its verified sources, or why it is unavailable
    """
    question = question.strip()
    if not question or "\n" in question or len(question) > MAX_QUESTION_CHARS:
        # Length only: a rejected question may be pasted code.
        logger.info("Research question rejected (length %d)", len(question))
        return _unavailable(
            f"question must be 1 line of at most {MAX_QUESTION_CHARS} characters"
        )

    cache = ctx.deps._cache
    cache_key = f"research:{question}"
    if cache_key in cache:
        return cast(str, cache[cache_key])

    calls = cast(int, cache.get("research_calls", 0))
    if calls >= settings.research_max_calls_per_review:
        logger.info("Research lookup limit reached; question skipped")
        return _unavailable("lookup limit reached for this review")
    # Counted before the first await so parallel calls cannot pass the cap.
    cache["research_calls"] = calls + 1
    logger.info("Research lookup %d: %s", calls + 1, question)

    try:
        result = await asyncio.wait_for(
            research_agent.run(question, usage_limits=UsageLimits(request_limit=3)),
            timeout=LOOKUP_TIMEOUT_SECONDS,
        )
        retrieved = _log_searches(result.all_messages())
        usage = result.usage
        logger.info(
            "Research tokens: input=%d output=%d",
            usage.input_tokens,
            usage.output_tokens,
        )
        sources = [
            url for url in result.output.source_urls if _normalise_url(url) in retrieved
        ]
        if sources:
            listed = "\n".join(f"- {url}" for url in sources)
            answer = f"{result.output.answer}\n\nSources:\n{listed}"
        else:
            answer = (
                f"{result.output.answer}\n\n"
                "Sources: none verified. Do not cite this in a comment."
            )
    except Exception:
        logger.warning("Research lookup failed", exc_info=True)
        return _unavailable("lookup failed")

    cache[cache_key] = answer
    return answer
