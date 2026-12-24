# Documentation search for the review agent

## Intent
Let review comments about library or framework behaviour rest on current
documentation instead of model memory. Start with OpenAI's built-in search, and
use what we learn to decide whether Firecrawl is worth adding.

## Approaches
| Approach | Gain | Cost |
|---|---|---|
| Prompt guidance for the reviewer's own `WebSearchTool` | Least code | One request holds private code and web access |
| **Separate search-only agent, exposed as a tool (chosen)** | Search model gets a short question, not the diff; cheaper model; per-review cap | Second agent; summaries may lose detail |
| Firecrawl search tool | Full page text, own caching and limits | New dependency, credits, queries sent to another company |

Within the chosen approach, the reviewer decides when to call it (agent
delegation). Having code decide up front was rejected: only the reviewer knows,
mid-review, what it is unsure about.

## Flow
    reviewer (gpt-6.2-sol, no web access)
      -> research_docs(question)          tool: guards, cache, logging
           -> research agent (gpt-6-luna, web search only, no deps, no other tools)
      <- answer + source URLs, or "unavailable"

## Changes
1. `src/agents/research_agent.py` (new): the search-only agent and its
   instructions. Structured output: answer and source URLs.
2. `src/tools/research_tools.py` (new): runs that agent for the reviewer.
3. `src/agents/code_reviewer.py`: remove `WebSearchTool`, register `research_docs`.
4. `src/models/outputs.py`: the answer model.
5. `src/config/settings.py`: research model (`gpt-6-luna`) and per-review cap (5).
6. `src/prompts/code_reviewer_prompt.py`: when to call it, no private code in
   questions, link a returned source in any comment that relies on it.
7. Unit tests for the tool's guards, logging and failure path.

The "when to search" rules are written by the repo owner.

## Behaviour of the tool
- Rejects questions over 300 characters or spanning several lines.
- Stops after the cap; repeated questions are answered from `deps._cache`.
- Never raises. A research failure must not reach `with_exponential_backoff`,
  which reruns the whole review and could post comments twice.
- Has its own `request_limit` and does not share the reviewer's usage, so
  research cannot use up the reviewer's 50-request limit. Logs tokens separately.
- Logs the question, the search queries and pages opened, and the call count.
- Returns only URLs that appear in the search's retrieved sources or opened pages.

## Non-goals
No Firecrawl, no domain list yet, no change to the conversation agent.

## Risks
- The reviewer can still put something private in a question. The length limit
  and prompt reduce this; the log only reveals it afterwards.
- A web page can still mislead the research agent, and so the reviewer.
- The cap counts research calls, not individual searches inside one call.
- The 300-character limit and cap of 5 are starting guesses.
- Pydantic AI 1.107.7 does not recognise `gpt-6-*` names; both models need a
  live run.

Research: `docs/research/2026-12-24-openai-web-search-tool.md`.

## Done when
On a few real PRs that use third-party libraries, the logs show research calls
where expected, no private code in questions or queries, and comments that relied
on research link to a source.
