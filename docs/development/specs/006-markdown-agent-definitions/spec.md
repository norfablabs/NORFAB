# Feature Specification: Markdown Agent Definitions

**Feature Branch** `master` (specification prepared on the current branch)  
**Created** 2026-11-24  
**Status** Draft  
**Acceptance** Pending maintainer review  
**Implementation** Planned  
**Input** Define agents with YAML frontmatter and a Markdown prompt, and select reusable tools from shared YAML files.

## Clarifications

### Session 2026-11-30

- Q: Which settings does a named agent profile inherit from the optional `default` entry? → A: Only `llm` and `guardrails`. Tool definitions, tool imports, and skills belong to the named profile.

- Q: How does the agent discover and load declared skills? → A: Use Deep Agents built-in discovery and on-demand reads through a scoped backend.

## User Scenarios & Testing

### User Story 1 - Author And Run A Markdown Agent (Priority: P1)

A network operator writes a readable interface health runbook with the agent's instructions and selected tool names in the same document.

**Why this priority**. Operators can review the procedure and the actions available to the agent together.

**Independent Test**. Load a Markdown equivalent of the existing interface health definition through a worker and compare its effective configuration and tool behavior with the YAML definition.

**Acceptance Scenarios**

1. **Given** equivalent Markdown and YAML files, **when** an operator invokes each through the existing worker interface, **then** both use the same prompt, model selection, tool names, argument schemas, fixed arguments, and job data routing.
2. **Given** equivalent file-backed Markdown and YAML profiles and a client `default` entry with model settings, limits, tools, and skills, **when** a user opens either profile, **then** it inherits only `llm` and `guardrails`. Neither profile inherits tool definitions, tool imports, or skills.

### User Story 2 - Reuse Tool Definitions (Priority: P2)

An operator selects named tools from shared YAML files and keeps long Jinja2 command templates in separate files.

**Independent Test**. Load an agent that selects two tools from a shared file with additional entries. Invoke the interface tool and verify that the worker renders the referenced template with the requested interface.

**Acceptance Scenarios**

1. **Given** a shared YAML file and an agent that selects two tools, **when** either entry point loads the agent, **then** it exposes exactly those two tools, even when discovery would otherwise expose additional tools.
2. **Given** a binding with a fixed command template URL and an interface argument routed through job data, **when** the agent calls the tool, **then** Nornir receives the URL and renders the template with that interface.
3. **Given** a malformed import, a missing selected name, or a name selected twice, **when** the agent loads, **then** the error identifies the agent source and the relevant import or tool before initialization.

### Edge Cases

- A prompt can contain any heading, horizontal rule, or fenced example. Everything after the closing frontmatter delimiter belongs to the prompt.
- A whitespace-only body supplies no prompt. Frontmatter can then supply `system_prompt`, including an explicit empty string. Existing defaults apply when neither location supplies a prompt.
- An explicit `tool_imports: []` selects no operational tools. When skills are declared, the scoped skill reader is still available. Omitting the field retains existing tool configuration and discovery behavior.

## Requirements

Choose the simplest approach that satisfies the requirements. Apply this rule to parsing, loading, tool imports, skills, guardrails, and tests. Reuse existing NorFab methods and built-in LangChain or Deep Agents features wherever they fit. Keep execution direct and add a helper, adapter, or custom behavior only when a stated requirement needs it.

### Functional Requirements

- **FR-001**. The agent worker MUST accept `.md` and `.markdown` at `nf://` and `git://` definition URLs through `agent_file`.
- **FR-002**. Client inventory MUST support `from_markdown_file` with the same path resolution and caching behavior as `from_yaml_file`. A profile declaring both fields MUST fail with a clear error. For file-backed Markdown and YAML profiles and inline profiles, the optional `client.agent_profiles.default` entry supplies only `llm` and `guardrails` to named profiles. Merge those two mappings using the named profile's values for overlapping keys.
- **FR-003**. Each Markdown file MUST begin with a line containing only `---`. The next unindented line containing only `---` closes the frontmatter. The frontmatter MUST be a single YAML mapping, which may be empty (`{}`). It accepts existing agent settings, including inline `tools` and `llm`, along with the fields defined here. An optional string `description` summarizes the agent.
- **FR-004**. A nonblank body MUST supply `system_prompt`. Preserve its Markdown source, including all headings, blank lines, rules, and fences. Reject a definition with both a nonblank body and a frontmatter `system_prompt` key.
- **FR-005**. Normalize Markdown in memory to the same configuration used by standalone YAML. Equivalent definitions MUST preserve defaults, model settings, tool schemas, fixed arguments, job data routing, and literal template text.
- **FR-006**. Reject missing delimiters, malformed YAML, invalid mapping shapes, unknown frontmatter fields, and invalid field values. When a YAML key appears more than once, the last value wins. Errors MUST identify the source and the offending field where applicable before model or tool initialization.
- **FR-007**. Existing YAML files and inline profiles MUST retain their supported format and follow the inheritance rules in FR-002. Preserve public task arguments and built-in `NorFab` agent behavior.
- **FR-008**. Authoring documentation MUST show the Markdown format, shared tools, template references, and how to load a definition from both the client and worker.
- **FR-009**. Markdown frontmatter and standalone YAML MAY declare `tool_imports`. Each entry MUST have a `from` File Sharing `nf://` URL and a nonempty `select` list of exact tool names. Each shared file MUST be a YAML mapping from tool names to existing inline tool definitions. Resolve imports through File Sharing on both entry points. Reject unreadable or malformed files, invalid bindings for selected tools, empty or unknown names, and duplicate selected names, identifying the source URL and tool where applicable.
- **FR-010**. An explicitly supplied `tool_imports` list MUST determine the entire operational tool set and exclude automatically discovered and unrelated harness tools. With declared skills, allow the built-in reader only for those published skill documents. Reject an agent file that explicitly declares both `tools` and `tool_imports`. Adding a definition to a shared file MUST leave the agent's selected tools unchanged until its selection changes.
- **FR-011**. A tool binding MAY pass a command template URL in its fixed arguments. Pass that URL through to the task unchanged so the task can load and render the template using its existing behavior.
- **FR-012**. Markdown frontmatter and standalone YAML MAY declare a `guardrails` mapping with one or more of `max_input_chars`, `max_tool_calls`, and `max_output_chars`. Each value MUST be a positive integer. Reject unknown names and invalid values.
- **FR-013**. `max_input_chars` MUST reject a request whose submitted text exceeds the limit before a model or tool call. `max_tool_calls` MUST cap individual tool calls dispatched for that request, including built-in skill reads, parallel calls, and retries. All dispatched tool calls share the same request budget. Reject an entire batch that would exceed the remaining budget before dispatching any call in that batch. `max_output_chars` MUST reject a final answer that exceeds the limit before the caller receives it, including when using streaming. Each limit applies independently per request. Omitted limits add no restriction. Report a violation through the existing client or worker error path and identify the guardrail that fired. Completed tool calls may already have effects when a later guardrail fires.
- **FR-014**. Markdown frontmatter and standalone YAML MAY declare a `skills` mapping from skill names to `nf://` URLs for `SKILL.md` files. Resolve these URLs through File Sharing on both entry points. Reject invalid references and require skill keys to be safe directory names.
- **FR-015**. Agents with declared skills MUST use Deep Agents built-in discovery and on-demand reads. Stage declared skill documents in a scoped read-only backend and let Deep Agents validate their metadata. The model may continue with the existing prompt and context without reading a skill. An invalid path returns a tool error through the built-in read flow, allowing the model to correct the path in its normal loop. Report File Sharing failures with the source URL. Deep Agents handles malformed skill metadata during discovery. Selecting a skill supplies instructions only. It MUST preserve the selected tool set and guardrails. Commands and other resources referenced by a skill remain subject to the agent's existing capabilities.

- **FR-016**. Use Deep Agents as the single runtime for all NorFab agents, including the built-in agent and agents without declared skills. Reuse LangChain ecosystem functionality wherever it can meet the feature requirements. NorFab MAY implement equivalent behavior only when existing functionality is unfit, no suitable integration option remains, and the design records the gap and alternatives evaluated.

- **FR-017**. Both entry points MUST accept `agent_profile` for an inventory entry or `agent_file` for a published definition. Accept one selector per call. Resolve the agent name from the call's `name` override, the selected inventory key, or the definition's name, in that order. Reject directly loaded definitions with no name in the call or file. Use the resolved name for runtime identity and storage.

### Markdown Parser Method

Define `NFAgent.parse_markdown` in [agent.py](../../../../norfab/core/agent.py) as a static method. Both loaders can call it before constructing an agent.

```python
@staticmethod
def parse_markdown(markdown: str, source: str) -> dict:
```

`markdown` is the loaded document. `source` is its path or URL for error messages. The method returns an agent configuration mapping and raises `ValueError` for invalid definitions, with the source and the offending field or location where applicable.

Keep the parser linear in this one method, with no parser-specific helper functions or methods. Locate the frontmatter delimiters, parse and validate the YAML mapping, then validate the prompt and add it to the mapping when present. Accept LF and CRLF delimiters and preserve the body as supplied, including its line endings. A blank body leaves the frontmatter prompt value intact if present. Return inline settings and unresolved references for the loading flow to apply or resolve. The parser performs no file access, profile merging, import or skill resolution, or agent initialization.

Verify source-specific errors for invalid delimiters, malformed YAML, invalid configuration fields, and prompt conflicts. Exercise prompt preservation and configuration equivalence through both public loading paths.

### Key Entities

- **Markdown Agent Definition**. YAML frontmatter followed by the agent's prompt in Markdown.
- **Shared Tool File**. A YAML mapping of tool names to descriptions, argument schemas, and task bindings.
- **Skill**. A reusable procedure published as a referenced `SKILL.md` file with a name, description, and Markdown instructions.

### Markdown Definition Format

Publish the shared tool file and command template through File Sharing. The agent selects the tools by name.

```markdown
---
name: interface-health
description: Review network interfaces for link and error issues.
llm:
  provider: ollama
  model: qwen3:4b
  base_url: http://127.0.0.1:11434
guardrails:
  max_input_chars: 4000
  max_tool_calls: 5
  max_output_chars: 8000
skills:
  interface-review: nf://skills/interface-review/SKILL.md
tool_imports:
  - from: nf://tools/interfaces.yaml
    select: [inspect_interfaces, list_devices]
---

Check interface health on the requested devices.

## Reporting Findings

For each finding, name the device and interface and quote the relevant link
state or counter.
```

Publish the following mapping as `nf://tools/interfaces.yaml`.

```yaml
inspect_interfaces:
  description: Read interface state and counters from matching devices.
  input_schema:
    type: object
    properties:
      FB:
        type: string
        description: Device name glob.
      interface_name:
        type: string
        description: Optional interface to inspect.
    required: [FB]
  norfab:
    service: nornir
    task: cli
    job_data: [interface_name]
    kwargs:
      commands: nf://cli/interface_checks.j2
list_devices:
  description: List available network devices.
  norfab:
    service: nornir
    task: get_nornir_hosts
```

## Success Criteria

### Measurable Outcomes

- **SC-001**. The existing interface-health fixture and its Markdown equivalent produce the same effective prompt, settings, tools, fixed arguments, and job data routing through both entry points.
- **SC-002**. A prompt containing headings, a horizontal rule, and fenced YAML reaches the agent with that content intact.
- **SC-003**. With two selected names, both entry points expose exactly two operational tools even after adding another tool to the shared file. An explicit empty import list exposes zero operational tools. If skills are declared, the skill reader rejects undeclared paths. A client profile inherits missing LLM and guardrail values from the optional `default` entry and takes zero tools or skills from that entry.
- **SC-004**. Malformed definitions and imports fail with source-specific errors before initialization. Existing YAML and profile checks continue to pass.
- **SC-005**. On both entry points, an oversized request makes zero model or tool calls, an over-budget batch dispatches zero additional calls, and an oversized answer reaches the caller only as a guardrail error.
- **SC-006**. An agent can see its declared skill's name and description, load its instructions, and retain the same tool selection and guardrails afterward.
- **SC-007**. The imported interface tool passes the template URL and interface job data to Nornir, which renders the expected commands per host.

## Assumptions

- The interface-health example assumes the configured model, published skill and template files, and Nornir service are available. The [Nornir CLI task documentation](../../../workers/nornir/services_nornir_service_tasks_cli.md) describes per-host rendering and job data.
- Delimiter scanning and YAML parsing are sufficient for this format. The prompt is preserved as source and headings have no configuration meaning.
- Shared tool files contain direct tool definitions. Each agent lists the shared files it uses.
