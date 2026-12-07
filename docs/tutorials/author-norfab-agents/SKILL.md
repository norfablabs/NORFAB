---
name: author-norfab-agents
description: Author, revise, or verify NorFab AI agent definitions in YAML or Markdown. Use this skill when choosing client or worker execution, binding NorFab tasks, or publishing tools, templates, and skills through File Sharing.
---

# Author NorFab AI Agents

Use this workflow when Codex, Copilot, Claude, or another coding agent is asked to produce a NorFab agent definition. Return the definition, any referenced files, the exact way to run it, and what you verified.

## 1. Choose The Execution Path

- Use the **client agent** for local NFCLI or Python conversations with follow-up questions. Reference a local definition under `client.agent_profiles` using `from_yaml_file` or `from_markdown_file`. Paths are relative to the inventory directory. Select the entry with `agent-profile` in NFCLI or `agent_profile` in Python.
- Use the **Agent worker** for a repeatable job that runs in a dedicated worker process. Place an inline definition under the worker's `agent_profiles` or publish a file and pass its URL with `agent-file` in NFCLI or `agent_file` in Python. Each invocation starts a fresh conversation.
- For a published definition, use `name` in the file or supply it in the call. A call's `name` overrides the inventory key or file's name. Use ASCII letters, digits, hyphens, and underscores. Use `agent_file` for the URL.
- Resolve model settings on the machine that will run the agent. A client definition can inherit `llm` and `guardrails` from `default`. The worker supplies `default_llm` when a definition omits `llm`. Read existing inventory for provider and credential conventions.

## 2. Define The Task And Tools

Write the prompt around a concrete outcome. Specify the input scope, the evidence to collect, and how to report missing evidence. Look up service and task names and arguments in the repository before authoring a binding. For this tutorial, the agent uses `nornir.get_nornir_hosts` to check whether a device is visible in inventory.

- **Named tool.** Under `tools`, bind a tool to a fixed `norfab.service` and `norfab.task`. Use `input_schema` for model-supplied arguments and `norfab.kwargs` for fixed arguments. Fixed arguments take precedence. The binding explicitly grants that service and task.
- **Discovered tasks.** Set `tools.norfab_services` to ordered rules using `service`, `tasks`, and optional `action`. The first match wins. The action defaults to `allow`, and unmatched tasks are excluded. Discovery is off when the list is absent or empty. Use explicit task names or narrow glob patterns to match the requested scope. If a named tool lets the model choose its service, the choices come from discovery rules for its task.
- **Shared tools.** Use `tool_imports` with `from: nf://…` and a `select` list. The referenced YAML maps tool names to bindings at its root. Use this in place of `tools`. An explicit import list also disables discovery, MCP, and RAG for that definition.
- **Long templates.** Publish a separate Jinja2 file and reference its `nf://` URL in a task argument that supports File Sharing. Declare template inputs in `input_schema`, list their names in `norfab.job_data`, and refer to them as `job_data.<name>` in the template. Keep the agent definition and shared tool files readable when a template grows. [Nornir CLI template examples](../../workers/nornir/services_nornir_service_tasks_cli.md)
- **Optional context.** Use `skills` for published `SKILL.md` procedures and `rag` for semantic search over reference material. Runbook paths and RAG indexes belong to the execution machine. The configured model can receive excerpts from skills, runbooks, or tool results. [Definition fields and examples](../../clients/define_an_agent.md)

## 3. Author A Minimal Definition

Save this as `inventory-review.md`. The YAML frontmatter holds settings. The Markdown body is the system prompt. For a `.yaml` definition, put the same settings at the root and move the prompt to a `system_prompt: |` block. This example expects model settings from client or worker inventory.

```markdown
---
name: inventory-review
description: Check whether a requested device is visible in Nornir inventory.
tools:
  find_hosts:
    description: List Nornir hosts matching a device name pattern.
    input_schema:
      type: object
      properties:
        FB:
          type: string
          description: Device name glob.
      required: [FB]
      additionalProperties: false
    norfab:
      service: nornir
      task: get_nornir_hosts
      kwargs:
        details: false
---

Use find_hosts to check the requested device. Report the matching names or say
that no device matched. If the tool fails, report that the check could not be completed.
```

To run locally, save it at `agents/inventory-review.md` relative to the inventory and add this profile under the existing `client` section:

```yaml
agent_profiles:
  inventory-review:
    from_markdown_file: ./agents/inventory-review.md
```

Use NFCLI chat or publish the file and submit a worker job. Replace `spine-1` with a device from your inventory.

=== "Client Agent"

    ```text
    nf# client-agent chat agent-profile inventory-review
    ```

    Ask `Is spine-1 visible in Nornir inventory?`

=== "Agent Worker"

    ```text
    nf# agent invoke agent-file nf://agents/inventory-review.md instructions "Is spine-1 visible in Nornir inventory?"
    ```

## 4. Verify What You Deliver

1. Check that the definition loads through the intended entry point. Resolve every published file from the execution environment. In a NorFab checkout, use `NFAgent.parse_markdown()` for Markdown and `AgentDefinition.model_validate()` to check parsed settings. Configuration validation does not prove the tool can run.
2. Check tool visibility. Use `/list-tools` in client chat or `agent.list_tools()` in Python. Confirm the requested NorFab tools are present and unrelated NorFab tasks are absent. Deep Agents' native tools have separate settings.
3. Invoke the agent against an appropriate test target. In the NorFab test suite, use the public client, File Sharing, and FakeNOS fixtures for network reads. Inspect the actual tool message or verbose result for task evidence. For the example, verify that `find_hosts` ran with the requested `FB` and returned the expected device name.
4. Report which files you authored, what you ran, and what remains unverified. If a model, worker, or published file is unavailable, identify the missing dependency and give the exact invocation for later verification.

Use the existing [Agent Worker Inventory](../../workers/agent/services_agent_service_inventory.md) and [Client Agent](../../clients/clients_agent.md) guides for deployment and setup details.
