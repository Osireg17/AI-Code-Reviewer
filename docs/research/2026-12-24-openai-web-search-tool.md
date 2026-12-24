# OpenAI `web_search` tool through Pydantic AI `WebSearchTool`

Researched 2026-12-24. Sources: OpenAI developer docs (Markdown versions), Pydantic AI docs, and the installed source of `pydantic-ai 1.107.7` and `openai 3.19.2`. No live API calls were made, so runtime behaviour is untested. "Inference" marks my own reading of the sources.

Short names used below:

- `[guide]` https://developers.openai.com/api/docs/guides/tools-web-search
- `[pricing]` https://developers.openai.com/api/docs/pricing
- `[data]` https://developers.openai.com/api/docs/guides/your-data
- `[luna]` https://developers.openai.com/api/docs/models/gpt-6-luna
- `[mcp]` https://developers.openai.com/api/docs/guides/tools-connectors-mcp
- `[api]` https://developers.openai.com/api/reference/resources/responses/methods/create
- `[pai-docs]` https://pydantic.dev/docs/ai/tools-toolsets/native-tools/ (describes a newer release than 1.107.7)
- `SP/` = `/Users/osiobomighie/Documents/Developer/AI-Code-Reviewer/.venv/lib/python3.12/site-packages/`

## 1. Model support

- `gpt-6-luna` supports `web_search` in the Responses API. Built-in tools require the Responses API, not Chat Completions. `reasoning.effort` defaults to `medium`. [luna]
- The model pages for these also list `web_search`: `gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6.1-terra`, `gpt-6-sol`, `gpt-5.6-luna`, `gpt-5.5`, `gpt-5.4`, `gpt-5.4-mini`, `gpt-5.4-nano`, `gpt-4.1`, `gpt-4.1-mini`, `gpt-4o`, `gpt-4o-mini` (`https://developers.openai.com/api/docs/models/<id>`). This is not a full list.
- **`gpt-4.1-nano` does not list `web_search`** (https://developers.openai.com/api/docs/models/gpt-4.1-nano). The project `CLAUDE.md` shows `OPENAI_MODEL=gpt-4.1-nano`.
- The web search context window is limited to 128k, even if the model's window is larger. [guide, "Limitations"]
- Pydantic AI 1.107.7 attaches `WebSearchTool` to any OpenAI model name on the Responses model (`SP/pydantic_ai/profiles/openai.py:22-24, 230-231`), so an unsupported model is not caught client-side.
- **1.107.7 does not recognise `gpt-6-*` names.** For `gpt-6-luna` its profile reports `supports_thinking`, `openai_supports_reasoning`, `openai_supports_encrypted_reasoning_content` and `openai_supports_phase` as `False` (checked by calling `openai_model_profile`; logic at `SP/pydantic_ai/profiles/openai.py:196-231`). Web search is still sent. Whether multi-step runs behave correctly with these flags off is untested.

## 2. Pricing and rate limits

- Web search: **$10.00 per 1,000 calls, plus search content tokens billed at model rates.** [pricing, "Built-in tools"]
- `gpt-6-luna` per 1M tokens: input $0.10, cached input $0.01, cache writes $0.125, output $0.50. Prompts over 272K input tokens cost more. [luna]
- So one search call costs $0.01 plus content tokens. Inference: at these token prices the call fee is likely the larger part.
- The fixed 8,000-token block per call applies only to `gpt-4o-mini` and `gpt-4.1-mini`. Token count per search for other models: not stated. [pricing]
- Search actions incur the tool-call cost. [guide, "Output and citations"] Whether `open_page` and `find_in_page` are billed as calls: not stated by OpenAI. Pydantic's docs say they are not counted as searches. [pai-docs]
- Rate limits: the same tiered limits as the underlying model. [guide, "Usage notes"] A separate web search limit: not stated.
- `gpt-6-luna` limits (RPM / TPM): Build 5,000 / 2,000,000; Launch 10,000 / 10,000,000; Grow 30,000 / 180,000,000; Free not supported. [luna]

## 3. Parameters

| API parameter | Meaning and limits | Sent by Pydantic AI 1.107.7? |
|---|---|---|
| `search_context_size` | `low` / `medium` (default) / `high`. Not an exact token count. [guide] | Yes, always (`SP/pydantic_ai/models/openai.py:2482-2483`) |
| `user_location` | `type: approximate`, `country` (two-letter ISO), `city`, `region`, `timezone` (IANA). [guide] If omitted, defaults to the United States (`SP/openai/types/responses/web_search_tool.py`, `UserLocation`) | Yes (`openai.py:2485-2488`) |
| `filters.allowed_domains` | Up to 100. No `http(s)://` prefix. Subdomains included. [guide] | Yes (`openai.py:2489-2492`) |
| `filters.blocked_domains` | Up to 100. [guide] Missing from the `openai` 3.19.2 types and the API reference's `filters` object [api] | **No. Silently dropped** |
| `external_web_access` | `false` = cache-only, fetches no new external content. Default `true`. [guide] | **No** |
| `return_token_budget` | `default` / `unlimited`, GPT-5+ reasoning search only. [guide] | **No** |
| `search_content_types`, `image_settings` | Image results. [guide] | **No** |

- `WebSearchTool` also has `max_uses`, documented as Anthropic only; the OpenAI mapping ignores it silently (`SP/pydantic_ai/native_tools/__init__.py`, `WebSearchTool`; `openai.py:2481-2493`).
- `[pai-docs]` describes `provider_settings` and `openai_include_web_search_results`. Neither is part of the 1.107.7 behaviour described here; do not rely on that page for the installed version.

## 4. Capping searches

- The API has a top-level `max_tool_calls`: the maximum total built-in tool calls **in one response**, shared by all built-in tools; further attempts are ignored. (`SP/openai/types/responses/response_create_params.py:111-117`; [guide, "Run longer web research"]; [api])
- Pydantic AI 1.107.7 has no setting for it, but passes `extra_body` to `responses.create` (`SP/pydantic_ai/models/openai.py:2385`). Inference, untested: `model_settings={"extra_body": {"max_tool_calls": 3}}` would apply the cap.
- The cap is per API request, not per agent run. An agent run makes several requests. Inference: the worst case per run is the cap times the number of requests, and requests are limited to 50 by default (`SP/pydantic_ai/usage.py:272`). OpenAI says to track the remaining budget yourself across responses. [guide]
- `UsageLimits.tool_calls_limit` does not limit searches. It counts locally executed function tools (`SP/pydantic_ai/tool_manager.py:735, 767`; `SP/pydantic_ai/_agent_graph.py:1703-1708`).

## 5. Response shape

### Raw API

- Each action is a `web_search_call` output item: `id`, `status`, `action`, `type`. (`SP/openai/types/responses/response_function_web_search.py`)
- `action.type` is one of:
  - `search`: `queries`, `query`, `sources` (all optional). Queries are "usually (but not always)" included. [guide]
  - `open_page`: `url` (optional)
  - `find_in_page`: `url`, `pattern`
- `open_page` and `find_in_page` are supported in reasoning models. [guide]
- Citations are `url_citation` annotations on `output_text` content: `url`, `title`, `start_index`, `end_index`. [guide]
- `sources` is the full list of URLs consulted, usually longer than the citations. Real-time feeds appear as `oai-sports`, `oai-weather`, `oai-finance`. It requires `include=["web_search_call.action.sources"]`. [guide, "Sources"]

### In `result.all_messages()` (1.107.7)

Each search action becomes two parts in the same `ModelResponse.parts` (`SP/pydantic_ai/models/openai.py:2112-2115, 4532-4563`):

| Class (`SP/pydantic_ai/messages.py`) | Fields |
|---|---|
| `NativeToolCallPart` (line 1905) | `tool_name == "web_search"`, `args` (the action dict minus `sources`, `None` values removed), `tool_call_id`, `id`, `provider_name` |
| `NativeToolReturnPart` (line 1359) | `tool_name == "web_search"`, `content = {"status": ..., "sources": [...]}`, `tool_call_id`, `provider_name` |

- `args` is, for example, `{"type": "search", "queries": [...]}` (plus `query` if the API sends it). Use `part.args_as_dict()` (line 1833).
- `ModelResponse.native_tool_calls` (line 2209) returns the (call, return) pairs.
- `content["sources"]` is present **only** with `OpenAIResponsesModelSettings(openai_include_web_search_sources=True)` (`openai.py:681-685, 2337-2338, 4546-4547`). Queries need no setting.
- Citations are **off by default**. With `openai_include_raw_annotations=True` they appear in `TextPart.provider_details["annotations"]` (`openai.py:693-700, 2071-2075`; `TextPart`, `messages.py:1599`).
- Inference, important here: the reviewer uses `output_type=CodeReviewResult` (`src/agents/code_reviewer.py:37`) and posts comments through function tools. Annotations attach only to free text (`output_text`), so structured output and tool arguments are unlikely to carry any `url_citation`.
- 1.107.7 does not report a search count in usage (no web search handling in `openai.py` usage mapping); count the parts. The newer docs describe `web_search_requests` in `RequestUsage.details`. [pai-docs]

## 6. Data retention, third parties, ZDR

- API data is not used for training; abuse monitoring logs are kept up to 30 days by default. `/v1/responses` keeps application state 30 days by default or with `store=true`. [data] Pydantic AI omits `store` unless `openai_store` is set (`openai.py:2378`).
- `/v1/responses` is ZDR eligible (approval required); ZDR forces `store=false`. No ZDR exception for web search is listed. [data]
- HIPAA/BAA: live web search is **not** eligible. Cache-only mode (`external_web_access: false`) is, with a ZDR project. [data, "Web Search"]
- "Data transmitted to third-party services over network connections is subject to their data retention policies." [data, under `/v1/responses`]
- Which search providers receive queries, what they receive, and how long they keep it: **not stated** in the pages checked (the web search guide, data controls, and https://openai.com/policies/sub-processor-list/ named no search provider in the text I extracted).
- Whether cache-only mode stops queries from leaving OpenAI: not stated.
- Regional processing for `/v1/responses Web Search` is listed for US and Europe. (https://developers.openai.com/api/docs/guides/data-residency)

## 7. Prompt injection and citation display

- OpenAI's example: a web page instructs the model to look up private data and put it in a URL; fetching the URL discloses it, even with read-only tools. [mcp, "Prompt injection"]
- OpenAI's advice: collect public facts in a request with only web search enabled, then pass them to a second request that has private data access. "This keeps customer records out of web queries and URLs." [mcp] The web search guide repeats: run public web search and private lookups in separate requests. [guide]
- Inference: our agent does the opposite. One request has private code, web search, and tools that post to GitHub (`src/agents/code_reviewer.py:40, 143-156`). Untrusted input also includes the PR diff itself. A prompt instruction is not an enforced control.
- A guarantee that the model will keep private data out of queries: not stated.
- Citation display requirement: "When your interface displays web results or information from them, you must show inline citations as prominent, clickable links." [guide, "Output and citations"]

## What this changes in the design

1. **"No search cap on OpenAI" is inaccurate.** `max_tool_calls` exists per API response and can likely be sent via `extra_body`. It is not a per-run cap. Test it once before relying on it.
2. **`gpt-6-luna` support is documented.** Still do a live run, because 1.107.7 treats it as a non-reasoning model. Check for errors with `gpt-4.1-nano` wherever `OPENAI_MODEL` overrides the default.
3. **Logging:** read `NativeToolCallPart` with `tool_name == "web_search"` from `result.all_messages()`. Log `queries` (fall back to `query`), and also `open_page` URLs and `find_in_page` patterns, since URLs are an exfiltration path. Count only `type == "search"` as searches.
4. **Failed runs lose the log.** `_run_code_review_agent` wraps `agent.run` in `with_exponential_backoff`, so failed attempts (still billed) have no `result`. `pydantic_ai.capture_run_messages()` (`SP/pydantic_ai/_agent_graph.py:2065`) around each attempt would capture them.
5. **Sources:** turn on `openai_include_web_search_sources` so links in comments can be checked against what was actually retrieved.
6. **Citations:** do not count on annotations. The prompt must require a clickable Markdown link in any comment that relies on a search, which the design already says; OpenAI makes this a requirement. Inference: a model-written URL can be wrong, hence item 5.
7. **Risk section:** note that OpenAI recommends separating web search from private data. If prompt-only control is not acceptable, the alternative is a separate search-only agent exposed as a tool. It receives a short question, not the diff; this narrows but does not remove the leak path.
8. **`external_web_access: false`** would reduce live fetching, but 1.107.7 cannot send it on the tool. `extra_body` is not a clean way either (inference: it would have to replace the whole `tools` array). The same applies to `blocked_domains`. `allowed_domains` works today.
