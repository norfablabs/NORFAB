# Feature Specification for The Claude Code Provider

**Created** 2026-12-15

**Status** Draft

## Objective

Run existing NorFab client and worker agents using Claude Code for model
inference. Use Anthropic's official Python `claude-agent-sdk` directly.
An operator can switch the provider in an agent definition and keep using the
same prompts, skills, tools, guardrails, and NorFab interfaces.

Deep Agents and LangGraph continue to orchestrate the agent. NorFab owns task
execution, policy enforcement, progress events, and conversation state. Drop-in
compatibility applies to NorFab agent behavior. Provider-specific API settings
are supported only where the SDK offers an equivalent.

## Configuration And Entry Points

```yaml
llm:
  provider: claude_code
  model: sonnet
```

- Accept the provider through the shared agent settings model and resolve it in
  `make_llm()`. Apply the same settings to inventory profiles and file-backed
  YAML or Markdown definitions, including existing inheritance rules.
- Accept a Claude Code model alias or model ID. If omitted, use the SDK default.
  Validate provider-specific settings and report unsupported options, such as
  direct API sampling settings, when loading the agent.
- Load the SDK as an optional dependency. Report missing dependencies, unsupported
  platforms, missing credentials, and CLI startup errors with actionable
  messages. Preserve existing provider defaults and the direct `anthropic` path.
- On a local client, support authentication performed by the official Claude Code
  installation, including the user's own sign-in where Anthropic permits it.
  On a shared worker, use an API key or supported inference-provider credentials
  supplied on the worker host. Keep credentials out of job arguments, agent
  definitions, checkpoints, and events. [Anthropic authentication guidance](https://code.claude.com/docs/en/legal-and-compliance)

## SDK Findings And Integration Requirements

1. **Model boundary.** Implement one NorFab-owned LangChain `BaseChatModel`
   adapter around the official Python SDK. The documented `query()` and
   `ClaudeSDKClient` interfaces run a Claude Code session and return typed
   asynchronous events. They are session interfaces, so feeding a string prompt
   alone does not establish parity with the Claude Messages API. Preserve system
   instructions, message order, assistant content, and tool-call/result
   relationships. Support the synchronous and asynchronous model paths used by
   Deep Agents. [Python SDK reference](https://code.claude.com/docs/en/agent-sdk/python)
2. **Tool definitions and dispatch.** Implement `bind_tools()` using the tool
   definitions supplied by LangGraph, including the existing names, descriptions,
   and JSON Schemas. The SDK can expose these schemas through an in-process MCP
   server. Map qualified MCP names back to the corresponding LangChain tool
   names and preserve call IDs and structured arguments. The bridge can return a
   result already produced by LangGraph. All tool execution goes through the
   existing graph, including imported and discovered tasks, profile MCP and RAG
   tools, and Deep Agents tools used to read declared skills.
   [SDK custom tools](https://code.claude.com/docs/en/agent-sdk/custom-tools)
3. **Structured round trip.** Evaluate the documented `PreToolUse` defer/resume
   path first. Defer a published MCP call before execution, emit its pending
   ID, name, and input as a LangChain tool call, and let LangGraph execute it.
   Resume with the same MCP definitions and return the matching LangGraph result
   through the bridge. Resume the SDK session without submitting a new user
   prompt while a call is pending. Preserve error results as errors. Validate
   multiple tool calls in one graph turn and consecutive tool turns with the
   chosen SDK version. The docs establish deferred calls, but full graph parity
   remains a feasibility question. If the SDK cannot represent the required
   sequence, record the unsupported case for review before changing the public
   requirements. [Claude Code deferred tool hooks](https://code.claude.com/docs/en/hooks#defer-a-tool-call)
4. **Conversation ownership.** Use LangGraph checkpoints as the source of truth.
   Scope any SDK session and pending calls to their owning graph conversation
   and execution context. Support the existing in-memory and SQLite behaviors,
   including restart with SQLite, list, resume, rename, and reset. Verify that a
   previous direct-API conversation can continue after a provider switch,
   including history that contains tool calls and results. Verify that concurrent
   threads and subagents cannot consume one another's pending results. Any SDK
   transcript needed for continuation must follow NorFab's storage scope and
   lifetime. A missing or mismatched session must surface an error if it cannot
   be rebuilt from graph state. Rebuilding context must never re-execute a
   completed task. [SDK session documentation](https://code.claude.com/docs/en/agent-sdk/sessions)
5. **Streaming and errors.** Translate SDK messages and partial events into
   LangChain messages and chunks. Use final tool blocks or deferred-call
   metadata for dispatch and deduplicate them against streamed blocks. Emit
   assistant text once. Preserve existing final text, verbose graph payload,
   tool listing, progress callbacks, and guardrail errors at the public boundary.
   Map SDK failures using terminal result status and SDK exceptions. Close or
   interrupt SDK work when iteration stops or a run is cancelled. A retry after
   a transport failure must not automatically repeat a dispatched job.
   [SDK streaming](https://code.claude.com/docs/en/agent-sdk/streaming-output) ·
   [Python result and error types](https://code.claude.com/docs/en/agent-sdk/python#resultmessage)
6. **Execution scope.** Disable Claude Code built-in tools, plugins, and ambient
   project or user tool configuration. Set strict MCP configuration and deny
   calls outside the tools published for the current graph invocation.
   `allowed_tools` only preapproves named tools, so it cannot serve as the
   enforcement boundary. Do not expose arbitrary SDK options that bypass these
   restrictions. Keep existing validation and `max_tool_calls` middleware in
   the NorFab path. SDK turn limits count agent turns.
   [SDK options](https://code.claude.com/docs/en/agent-sdk/python#claudeagentoptions) ·
   [SDK permissions](https://code.claude.com/docs/en/agent-sdk/permissions)

## Repository Scope

Integrate through `norfab/core/agent.py` and
`norfab/models/agent_configuration.py`. Keep the SDK adapter in a private core
module and use the existing tool definitions and dispatch methods. Use the official
SDK as the only new provider dependency. Record its supported version and
platforms once the feasibility checks are complete. Update the agent definition
guide, worker authentication guidance, and changelog when the provider ships.

## Acceptance Scenarios

1. **Client and worker selection.** Run the same definition through
   `NFPClient.get_agent()` and the Agent worker's `invoke` task through
   `NFPClient.run_job()`. Both use Claude Code and return the usual public
   result. With verbose mode enabled, both expose the existing graph payload.
2. **Tool parity.** Use a read-only task whose result contains a fixture value
   available only to the tool. Confirm that the response incorporates the value,
   fixed arguments and job data reach the task, and the call occurs once.
   Exercise multiple tools, tool errors, schema constraints, and an excluded
   service. Verify declared skills and the existing MCP and RAG integration
   through the same graph tool interface.
3. **Streaming and limits.** Receive answer chunks before completion, receive
   existing progress events, and enforce configured input, output, and tool
   limits. Confirm a tool request beyond the limit triggers the existing
   guardrail error and never dispatches an extra job.
4. **History and isolation.** Continue a conversation after a tool result,
   including after a provider switch and after reopening SQLite-backed client
   history. Run overlapping requests on different threads and verify each gets
   only its own results. Verify stopping a stream releases the SDK resources.
5. **Errors and regression.** Exercise credential and process failures, an
   interrupted deferred call, and ambient Claude Code configuration containing
   an unrelated tool. Verify failures surface through existing interfaces,
   unrelated tools stay inaccessible, and standard providers work without
   installing the SDK.

## Verification

Extend the public-client integration coverage in
`tests/clients/agent/test_client_agent.py` and
`tests/services/agent/test_worker.py` with focused scenarios. Use test inventory
and a real authenticated SDK for the live provider cases. Keep live cases
opt-in and use read-only fixture tasks. Verify the supported Windows client and
Linux worker environments, including shutdown and credential handling.

Run from the repository root after setting up the test inventory and provider
credentials for the selected cases.

```bash
uv sync --locked --python 3.12 --extra full --extra docs
uv run inv checks
uv run pytest tests/clients/agent/test_client_agent.py tests/services/agent/test_worker.py
```

## Open Feasibility Questions

- Can the Python SDK restore the required structured history from LangGraph,
  including conversations first recorded through the Claude API?
- Can defer/resume round-trip all calls in a parallel tool message, including
  mixed success and failure, without dropping or replaying a call?
- Which SDK and bundled Claude Code version combination supports the required
  behavior on Windows and Linux, and how will any retained SDK transcripts
  follow the configured NorFab memory lifetime?

These are release gates. The official documentation establishes the SDK
primitives. A live SDK probe must establish their compatibility with NorFab.
