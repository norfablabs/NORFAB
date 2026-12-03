# Implementation Plan For Markdown Agent Definitions

**Branch** `006-markdown-agent-definitions`  
**Date** 2026-11-30  
**Specification** [Markdown Agent Definitions](spec.md)  
**Implementation** Planned

## Summary

Load Markdown through the existing client and worker entry points and normalize it to the agent configuration mapping. Build imported tools through the existing native bindings and enforce request limits in the shared agent runtime.

## Technical Context

Use the repository's Python environment, PyYAML, LangChain, pytest, and NorFab File Sharing. Add Deep Agents to the relevant agent installation extras and update the lockfile after verifying compatibility with the existing LangChain pins. Use Deep Agents as the single runtime for all agents. Enable skill discovery when skills are declared. Verify existing agent behavior before replacing the shared constructor. Keep the existing client profile cache and worker invocation lifecycle.

## Constitution Check

Pre-design and post-design review pass. The design keeps the parser in one linear method and leaves file access at the existing loading boundaries. Existing public task arguments are preserved. The spec explicitly changes named-profile inheritance. Verify through focused public client and worker tests, and document delivered behavior in the agent guides and changelog during implementation.

## Project Structure

| Location | Change |
| --- | --- |
| `norfab/core/agent.py` | Markdown parser, shared reference resolution and agent execution limits |
| `norfab/core/client.py` | Profile file selection, filtered defaults, and existing cache |
| `norfab/workers/agent_worker/agent_worker.py` | Definition format selection and existing worker fallback |
| `tests/core/test_agent.py` | Focused parser, client, and deterministic runtime coverage |
| Agent worker integration suite | Public worker invocation and error coverage |

## Implementation Sequence

1. Add static `NFAgent.parse_markdown(markdown, source)`. Scan exact delimiter lines with endings retained, safely parse YAML and add the unchanged nonblank body as the prompt. Keep parser-specific logic inside the method.
2. Route Markdown through the existing profile and worker loaders. Filter copied client defaults to `llm` and `guardrails` before using `merge_recursively`. Preserve line endings when reading definitions. Retain worker `default_llm` fallback and current cache and cleanup paths.
3. Resolve shared YAML through File Sharing and validate selected bindings before model construction. Pass the output of `make_agent_inline_tools` to agent creation. Explicit imports bypass automatic operational tool discovery.
4. Resolve and validate declared `SKILL.md` files before model construction. Stage them at `/skills/<name>/SKILL.md` in a scoped, read-only backend. Configure Deep Agents with `skills=["/skills/"]` and the existing configured model and tools. Verify the model sees the configured operational tools and the built-in skill reader, and that the reader can access only the declared documents. Let Deep Agents handle discovery, no-skill requests, and read errors through its normal model loop.
5. Verify LangChain's `ToolCallLimitMiddleware` against the pinned version for whole-batch rejection, request-local counting, and retries. Count built-in skill reads as tool calls. Reuse the middleware wherever it satisfies the requirement. Document the gap before adding any pre-dispatch extension. Check input before execution and validate the final answer before delivery. Capped streams yield zero answer text on rejection. Uncapped streams retain progressive delivery.
6. Verify the scenarios in the [quickstart](quickstart.md), including the client and worker skill paths and a request with zero imported tools. Update the worker task docstring and authoring documentation.

See [research](research.md), [data model](data-model.md), and [definition reference](contracts/definitions.md).
