"""Unit tests for the search-only research agent."""

from pydantic_ai import WebSearchTool, models
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from src.agents.research_agent import research_agent
from src.config.settings import settings

models.ALLOW_MODEL_REQUESTS = False


async def test_research_agent_can_only_search():
    seen = {}

    def fake(messages, info: AgentInfo) -> ModelResponse:
        seen["params"] = info.model_request_parameters
        args = {"answer": "a", "source_urls": []}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    with research_agent.override(model=FunctionModel(fake)):
        result = await research_agent.run("How does httpx handle timeouts?")

    assert result.output.answer == "a"
    assert [type(t) for t in seen["params"].native_tools] == [WebSearchTool]
    assert seen["params"].function_tools == []


def test_research_settings_defaults():
    assert settings.research_model == "gpt-6-luna"
    assert settings.research_max_calls_per_review == 5
