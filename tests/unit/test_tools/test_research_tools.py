"""Unit tests for the research_docs tool."""

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import models
from pydantic_ai.messages import (
    ModelResponse,
    NativeToolCallPart,
    NativeToolReturnPart,
    ToolCallPart,
)
from pydantic_ai.models.function import FunctionModel

from src.agents.research_agent import research_agent
from src.tools import research_tools
from src.tools.research_tools import research_docs

models.ALLOW_MODEL_REQUESTS = False
FAILED = "Research unavailable: lookup failed. Continue the review without it."


@pytest.fixture
def ctx():
    context = MagicMock()
    context.deps._cache = {}
    return context


def fake_model(cited, sources):
    def respond(messages, info):
        search = {"type": "search", "queries": ["httpx timeout default"]}
        content = {"status": "completed"}
        if sources is not None:
            content["sources"] = [{"type": "url", "url": u} for u in sources]
        return ModelResponse(
            parts=[
                NativeToolCallPart("web_search", search, tool_call_id="1"),
                NativeToolReturnPart("web_search", content, tool_call_id="1"),
                ToolCallPart(
                    info.output_tools[0].name,
                    {"answer": "Five seconds.", "source_urls": cited},
                ),
            ]
        )

    return FunctionModel(respond)


async def ask(ctx, question, cited=(), sources=()):
    with research_agent.override(model=fake_model(list(cited), sources)):
        return await research_docs(ctx, question)


async def test_returns_only_retrieved_sources(ctx):
    out = await ask(
        ctx,
        "q",
        cited=["https://a.dev/x", "https://made.up/y"],
        sources=["https://a.dev/x"],
    )
    assert out == "Five seconds.\n\nSources:\n- https://a.dev/x"


async def test_url_variants_match(ctx):
    out = await ask(
        ctx,
        "q",
        cited=["https://a.dev/x/#s"],
        sources=["https://a.dev/x?utm_source=openai"],
    )
    assert "https://a.dev/x" in out


async def test_missing_sources_is_marked_unverified(ctx):
    out = await ask(ctx, "q", cited=["https://a.dev/x"], sources=None)
    assert (
        out == "Five seconds.\n\nSources: none verified. Do not cite this in a comment."
    )


@pytest.mark.parametrize("question", ["", "  ", "a\nb", "x" * 301])
async def test_rejects_bad_questions_without_logging_them(ctx, question, caplog):
    caplog.set_level(logging.INFO)
    with patch.object(research_agent, "run", AsyncMock()) as run:
        out = await research_docs(ctx, question)
    assert out.startswith("Research unavailable: question must be")
    run.assert_not_called()
    assert "x" * 301 not in caplog.text and "a\nb" not in caplog.text


async def test_accepts_300_characters(ctx):
    assert (await ask(ctx, "x" * 300)).startswith("Five seconds.")


async def test_cap_holds_for_parallel_calls(ctx):
    with research_agent.override(model=fake_model([], [])):
        results = await asyncio.gather(*(research_docs(ctx, f"q{i}") for i in range(7)))
    assert sum("lookup limit reached" in r for r in results) == 2
    assert ctx.deps._cache["research_calls"] == 5


async def test_repeat_question_is_cached(ctx):
    first = await ask(ctx, "q")
    assert await ask(ctx, "q") == first
    assert ctx.deps._cache["research_calls"] == 1


async def test_failure_returns_message(ctx):
    boom = AsyncMock(side_effect=TimeoutError("connection timeout"))
    with patch.object(research_agent, "run", boom):
        assert await research_docs(ctx, "q") == FAILED
    assert "usage" not in boom.call_args.kwargs
    assert boom.call_args.kwargs["usage_limits"].request_limit == 3


async def test_hung_lookup_times_out(ctx, monkeypatch):
    async def hang(*args, **kwargs):
        await asyncio.sleep(10)

    monkeypatch.setattr(research_tools, "LOOKUP_TIMEOUT_SECONDS", 0.01)
    with patch.object(research_agent, "run", hang):
        assert await research_docs(ctx, "q") == FAILED


async def test_logs_question_and_search_queries(ctx, caplog):
    caplog.set_level(logging.INFO)
    await ask(ctx, "How long is the httpx timeout?")
    assert "How long is the httpx timeout?" in caplog.text
    assert "httpx timeout default" in caplog.text
