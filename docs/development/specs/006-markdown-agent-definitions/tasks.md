# Tasks For Markdown Agent Definitions

Use the [plan](plan.md), [specification](spec.md), and [validation quickstart](quickstart.md). Paths are relative to the repository root.

## Phase 1 - Setup

- [X] T001 Run the existing agent baseline with `uv run pytest tests/core/test_agent.py` and reuse its broker, client and deterministic model patterns.

## Phase 2 - Foundational Work

- [X] T002 Add static `NFAgent.parse_markdown(markdown, source)` in `norfab/core/agent.py`. Keep delimiter scanning, safe YAML parsing, nested duplicate-key detection, field validation and prompt extraction in one linear method. Accept LF and CRLF, preserve body text, and report source-specific errors. Leave references unresolved.

## Phase 3 - User Story 1 - Author And Run A Markdown Agent (P1)

**Independent test.** Equivalent Markdown and YAML definitions produce the same effective prompt, model configuration, tools and native task arguments on each loading path.

### Tests

- [ ] T003 [US1] In `tests/core/test_agent.py`, load equivalent definitions with `client.get_agent`. Check that Markdown prompt syntax survives intact, repeated loads return the cached agent, and named inline and file-backed profiles inherit only missing `llm` and `guardrails` values.
- [ ] T004 [US1] In `tests/core/test_agent.py`, use the test broker and public `run_job` to compare Markdown and YAML worker definitions. Use the existing interface-health fixture in `tests/nf_tests_inventory/agents/client_agent_interface_health_checker.yaml` as the basis for preserving fixed arguments and job data. Add focused public loader cases for malformed frontmatter and conflicting profile file settings.

### Implementation

- [X] T005 [P] [US1] In `norfab/core/client.py`, select the local profile loader, preserve Markdown line endings, reject both file selectors, and use the existing recursive merge on copied `llm` and `guardrails` defaults before caching the successful agent.
- [X] T006 [P] [US1] In `norfab/workers/agent_worker/agent_worker.py`, select the parser for Markdown URLs on the existing `nf://` and `git://` paths. Preserve source text, default LLM fallback, built-in agent behavior, worker failure reporting and cleanup. Update the Google-style `AgentWorker.invoke` docstring with the supported formats and URLs, default model fallback, and source-specific definition errors.

## Phase 4 - User Story 2 - Reuse Tool Definitions (P2)

**Independent test.** Each entry point exposes exactly the named tools from a larger shared file. Calling the interface tool sends the fixed template URL and interface job data to Nornir.

### Tests

- [ ] T007 [US2] In `tests/core/test_agent.py`, use real File Sharing and public agent entry points to verify exact tool selection, the empty list, and source-specific failure for an unknown name. Use a deterministic model and check the native task arguments. Verify rendered commands against Nornir as described in `docs/development/specs/006-markdown-agent-definitions/quickstart.md`.

### Implementation

- [ ] T008 [US2] In `norfab/core/agent.py`, resolve imports before model construction. Each entry has a File Sharing URL in `from` and nonempty exact names in `select`. Each selected name is unique across the definition. Reject invalid sources, unknown names and invalid selected bindings with source details.
- [ ] T009 [US2] In `norfab/core/agent.py`, reject simultaneous explicit imports and inline tools and make explicit imports authoritative, including an empty list. Reuse the existing native tool builder and task dispatch with fixed arguments and job data keys. Pass template URLs unchanged.

## Phase 5 - Shared Skills And Guardrails

Before switching the shared constructor to Deep Agents, verify that it preserves the built-in agent and existing YAML profiles, including model-visible tools, callbacks, streaming, verbose results, and SQLite conversation resume. Record results in research.md. Report any parity blocker before switching.

- [X] T010 Resolve a compatible Deep Agents release for the agent extras in pyproject.toml and regenerate uv.lock. Verify installation with the existing LangChain pins and report any required pin changes.
- [ ] T011 In docs/development/specs/006-markdown-agent-definitions/research.md, record the pinned-version verification of built-in skill loading and LangChain tool-call limits, including atomic batch rejection and retries. Reuse suitable built-ins and justify any fallback under FR-016.
- [ ] T012 In `tests/core/test_agent.py`, exercise declared skill selection through `get_agent().invoke()` and worker `run_job` with deterministic responses. Check that selected instructions reach the model, callable tools stay fixed, and Deep Agents handles invalid skill metadata during discovery. Cover no skill read, a scoped built-in read with empty imports, and a rejected undeclared path. With a budget of one, verify that reading a declared skill consumes the allowance and a subsequent NorFab tool call is rejected before dispatch.
- [X] T013 In `norfab/core/agent.py`, resolve declared skills through File Sharing and validate each declared name and metadata description before construction. Switch the shared constructor to Deep Agents for all agents. Configure built-in discovery and reads when skills are declared, with a backend scoped to declared skill files. Exclude unrelated harness tools and count dispatched skill reads under the configured tool budget.
- [ ] T014 In `tests/core/test_agent.py`, exercise each limit separately through public invocation or streaming. Check zero model calls on oversized input, zero dispatches from an oversized parallel batch, request-local budgets, and zero delivered text on an oversized capped stream, including when a prior model turn emitted intermediate text. Check worker failure reporting through `run_job`.
- [ ] T015 In `norfab/core/agent.py`, validate positive integer limits for submitted text, tool calls and final text. Enforce the input limit before execution and use one request-local budget for all dispatched calls. Start with LangChain's built-in limiter and add a pre-dispatch check only if the pinned version requires it to reject a whole over-budget batch. Keep retries within the cap.
- [ ] T016 In `norfab/core/agent.py`, validate final text before returning it and buffer output-limited streams until validation passes. Preserve progressive streaming for uncapped requests.

## Phase 6 - Documentation And Verification

- [X] T017 Document Markdown setup, tool imports, skill references and limits in `docs/clients/clients_agent.md` and `docs/workers/agent/services_agent_service_inventory.md`. Record the user-facing change in `docs/norfab_changelog.md`.
- [ ] T018 Run the focused suite, lint and docs commands in `docs/development/specs/006-markdown-agent-definitions/quickstart.md`. Run the worker and Nornir scenario there and record any unavailable prerequisites.

## Dependencies And Execution Order

T001 precedes T002. US1 tests establish expected behavior before T005 and T006, which can proceed in parallel because they change separate loaders. US2 builds on both loaders. T009 follows T008 because both change the shared runtime. Land skills and limits in separate verified increments after the import path works. T017 follows the runtime changes, and T018 verifies the completed feature.

## Implementation Strategy

Use US1 as the first deliverable. Run the existing agent baseline and the public client and worker equivalence checks before adding shared imports. Next verify US2 with real File Sharing and the native Nornir binding. Add skills and guardrails with deterministic checks through the same public entry points.
