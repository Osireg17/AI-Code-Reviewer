"""Search-only agent that looks up public library documentation.

It deliberately has no dependencies and no function tools, so it sees nothing
about the pull request beyond the question it is asked.
"""

import os

from pydantic_ai import Agent, WebSearchTool
from pydantic_ai.capabilities import NativeTool
from pydantic_ai.models.openai import (
    OpenAIResponsesModel,
    OpenAIResponsesModelSettings,
)

from src.config.settings import settings
from src.models.outputs import ResearchAnswer
from src.prompts.research_agent_prompt import RESEARCH_PROMPT

if settings.openai_api_key:
    os.environ["OPENAI_API_KEY"] = settings.openai_api_key

research_agent = Agent(
    model=OpenAIResponsesModel(settings.research_model),
    output_type=ResearchAnswer,
    instructions=RESEARCH_PROMPT,
    model_settings=OpenAIResponsesModelSettings(openai_include_web_search_sources=True),
    capabilities=[NativeTool(WebSearchTool())],
)
