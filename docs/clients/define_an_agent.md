# Define An Agent

Define an agent when you want a repeatable set of instructions, model settings, and tools for a task such as reviewing network interfaces. The same definition works with the client agent and the Agent service.

## Choose Where To Run The Agent

### Client Agent

Runs on your machine when you start NFCLI chat or use the Python client, much like a coding agent you launch locally. Use it to investigate an outage and ask follow-up questions about a port in the same conversation.

The client agent reads your local runbooks and stores its RAG index on your machine. It downloads published skills from File Sharing and loads them locally. If you use a remotely hosted model, the client sends it the prompt and any relevant excerpts from runbooks, skills, or tool results.

```mermaid
flowchart LR
    subgraph Local[Your machine]
        User[You] -->|Question or follow-up| Client[Client agent in NFCLI or Python]
        Client -->|Reply| User
    end
    subgraph NorFab[NorFab infrastructure]
        Broker[NorFab broker] <-->|Jobs and results| Nornir[Nornir workers]
        Broker <-->|Jobs and results| Netbox[Netbox workers]
        Broker <-->|File requests and results| Files[File Sharing workers]
    end
    Client <-->|Tool requests and results| Broker
    Client <-->|Prompts and responses| ClientLLM[LLM - local or hosted]
```

### Agent Worker

Runs the agent harness in a dedicated NorFab process, typically on a server, like a separately hosted OpenClaw or Hermes-style agent. Use it to submit a scheduled interface health check and collect the result. Each job starts a fresh conversation.

```mermaid
flowchart LR
    Caller[Your client or scheduled job] <-->|Submit job and receive result| Broker
    subgraph NorFab[NorFab infrastructure]
        Broker[NorFab broker] <-->|Agent job and result| Worker[Agent harness in a dedicated worker process]
        Worker <-->|Tool requests and results| Broker
        Broker <-->|Jobs and results| Nornir[Nornir workers]
        Broker <-->|Jobs and results| Netbox[Netbox workers]
        Broker <-->|File requests and results| Files[File Sharing workers]
    end
    Worker <-->|Prompts and responses| WorkerLLM[LLM - local or hosted]
```

Both can load the same published agent definition.

| Feature | Client agent | Agent worker |
| --- | --- | --- |
| Where it runs | On your machine, inside NFCLI or the Python client. | In a dedicated NorFab worker process, typically on a server. |
| How you use it | Start a chat or call the agent from Python. | Submit an `agent invoke` job and collect the result. |
| Conversation | Ask follow-up questions in the same conversation. SQLite can preserve it across client restarts. | Each job starts a fresh conversation. Include the context the worker needs in the request. |
| Runbooks and skills | The client stores its RAG index and loads skills on your machine. | The worker stores its RAG index and loads skills on the worker machine. |
| Typical use case | Investigate an outage and ask follow-up questions about a port. | Run scheduled health checks and send the results to a reporting workflow. |

## Start With A Working Definition

Save the example as `interface-review.yaml` or `interface-review.md`. Use a model available to the machine running the agent. This example uses Ollama with a model that supports tool calls and gives the agent a NorFab tool that lists Nornir hosts.

In YAML, put the prompt in `system_prompt`. In Markdown, put settings between the opening and closing `---` lines and write the system prompt below them.

=== "YAML"

    ```yaml
    name: interface-review
    description: Review the device scope of an interface investigation.
    llm:
      provider: ollama
      model: qwen3:8b
    tools:
      list_devices:
        description: List the devices available to review.
        norfab:
          service: nornir
          task: get_nornir_hosts
    system_prompt: |
      List the devices in scope for the requested review. Ask for the intended device scope if it is unclear.
    ```

=== "Markdown"

    ```markdown
    ---
    name: interface-review
    description: Review the device scope of an interface investigation.
    llm:
      provider: ollama
      model: qwen3:8b
    tools:
      list_devices:
        description: List the devices available to review.
        norfab:
          service: nornir
          task: get_nornir_hosts
    ---

    List the devices in scope for the requested review. Ask for the intended device scope if it is unclear.
    ```

## Load The Definition

### Client Agent

Add a profile under `client.agent_profiles` in your inventory. Select the field that matches your file format. Paths resolve from the inventory directory.

=== "YAML Definition"

    ```yaml
    client:
      agent_profiles:
        interface-review:
          from_yaml_file: ./agents/interface-review.yaml
    ```

=== "Markdown Definition"

    ```yaml
    client:
      agent_profiles:
        interface-review:
          from_markdown_file: ./agents/interface-review.md
    ```

=== "NFCLI"

    ```text
    nf# client-agent chat agent-profile interface-review
    ```

=== "Python"

    ```python
    agent = client.get_agent(agent_profile="interface-review")
    print(agent.invoke("List the devices available for review."))
    ```

You can also put the settings directly under a client profile. The optional `default` entry supplies model settings and guardrails. Settings in the selected definition take precedence for overlapping keys.

### Agent Service

Publish the file through File Sharing and pass its URL to the worker. You can also put a definition inline under `agent_profiles` in the worker inventory and select it with `agent-profile` in NFCLI or `agent_profile` in Python. The worker uses its `default_llm` when the agent omits model settings.

=== "NFCLI"

    ```text
    nf# agent invoke agent-file nf://agents/interface-review.md instructions "List the devices available for review."
    ```

=== "Python"

    ```python
    results = client.run_job(
        service="agent",
        task="invoke",
        kwargs={
            "agent_file": "nf://agents/interface-review.md",
            "instructions": "List the devices available for review.",
        },
    )
    ```

The client and Agent worker accept `nf://`, `git://`, `http://`, and `https://` definition URLs in `agent-file` or `agent_file`. Use a URL ending in `.md` or `.markdown` for Markdown.

The agent name comes from the call's `name`, then the selected inventory key, then the file's `name`. A directly loaded file needs a name in the call or the definition. Use ASCII letters, digits, hyphens, and underscores.

## Configure The Model

Set `provider` and `model` for the model you want to use. The provider defaults to `openai`. Use `api_key` when you need to pass a credential explicitly, or configure the provider's environment on the machine running the agent. Use `base_url` for a custom endpoint and `temperature` when your model supports it. Additional LLM settings are forwarded to the provider.

=== "YAML"

    ```yaml
    llm:
      provider: openrouter
      model: openrouter/free
      base_url: https://openrouter.ai/api/v1
      temperature: 0.1
    ```

=== "Markdown"

    ```markdown
    ---
    llm:
      provider: openrouter
      model: openrouter/free
      base_url: https://openrouter.ai/api/v1
      temperature: 0.1
    ---
    ```

| Provider | Installable adapter |
| --- | --- |
| `openai`, `openrouter` | `langchain-openai` |
| `anthropic` | `langchain-anthropic` |
| `ollama` | `langchain-ollama` |
| `groq` | `langchain-groq` |
| `mistral` | `langchain-mistralai` |
| `google` | `langchain-google-genai` |
| `bedrock` | `langchain-aws` |

## Choose Which Tools The Agent Can Use

The examples below show sections you can add to your definition. In Markdown, merge each example's settings into the frontmatter of your file.

### Define Inline Tools

Add named tools under `tools` to give the model a specific task, a description, and a JSON Schema for the arguments it can supply. A fixed service and task are an explicit binding.

### Select Discovered NorFab Tasks

Add `tools.norfab_services` to discover and expose permitted tasks alongside named tools. An omitted or empty list exposes no discovered tasks.

```yaml
tools:
  norfab_services:
    - service: nornir
      tasks: [get_nornir_hosts]
    - service: netbox
      tasks: ["get_*"]
```

Use glob patterns for `service` and entries in `tasks`. Rules run in order, with the first match deciding access. The default action for a matching rule is `allow`. Set `action: reject` to exclude a match before a broader allow rule. Unmatched tasks are excluded. To opt in to all discoverable tasks, use a rule with `service: "*"` and `tasks: ["*"]`.

If a named tool lets the model choose the service, its choices are limited to services approved for that task. A named tool with a fixed service and task is configured separately from discovery.

### Bind An Interface Check

This example replaces the starter's `tools` section. It passes a device filter to Nornir and uses `job_data` to pass an interface name to a published command template.

=== "YAML"

    ```yaml
    tools:
      inspect_interface:
        description: Read interface details for a named interface on matching devices.
        input_schema:
          type: object
          properties:
            FB:
              type: string
              description: Device name glob.
            interface:
              type: string
              description: Interface name.
          required: [FB, interface]
        norfab:
          service: nornir
          task: cli
          job_data: [interface]
          kwargs:
            commands: nf://agents/templates/interface-check.j2
    ```

=== "Markdown"

    ```markdown
    ---
    tools:
      inspect_interface:
        description: Read interface details for a named interface on matching devices.
        input_schema:
          type: object
          properties:
            FB:
              type: string
              description: Device name glob.
            interface:
              type: string
              description: Interface name.
          required: [FB, interface]
        norfab:
          service: nornir
          task: cli
          job_data: [interface]
          kwargs:
            commands: nf://agents/templates/interface-check.j2
    ---
    ```

Publish the referenced template as `nf://agents/templates/interface-check.j2`. Adjust the command to your platform.

```jinja
show interfaces {{ job_data.interface }}
```

| Tool field | Use |
| --- | --- |
| `description` | Tell the model when to call the tool. |
| `input_schema` | Describe inputs with JSON Schema. NorFab validates model-supplied arguments against it before dispatch. Omit for a tool without inputs. |
| `norfab.service` | Select the NorFab service. If omitted, expose a `service` argument in the schema. |
| `norfab.task` | Select the task to run. |
| `norfab.kwargs` | Set fixed task arguments. They take precedence over model-supplied values. |
| `norfab.job_data` | Send the listed arguments as task template data. |

### Select Tools From A Shared File

Save a shared YAML file containing tool names and definitions at its root. For example, publish the `inspect_interface` mapping above, without its enclosing `tools` key or `norfab_services` setting, as `nf://agents/shared-tools.yaml`. Select only the tool names this agent needs.

=== "YAML"

    ```yaml
    tool_imports:
      - from: nf://agents/shared-tools.yaml
        select: [inspect_interface]
    ```

=== "Markdown"

    ```markdown
    ---
    tool_imports:
      - from: nf://agents/shared-tools.yaml
        select: [inspect_interface]
    ---
    ```

Choose either `tools` or `tool_imports`. An explicit import list turns off automatic NorFab task discovery, MCP, and runbook retrieval for that agent. Use `tool_imports: []` to select no NorFab tools. Deep Agents supplies built-in tools separately, including file operations on conversation files. In NFCLI chat, run `/list-tools` to see the active agent's tools.

### Connect MCP Tools

Enable MCP on a definition with inline tools or automatic discovery. Configure one or more servers. The machine running the agent needs the MCP adapter and access to the server. The stdio example assumes the server script is installed on that machine.

=== "YAML"

    ```yaml
    mcp:
      enabled: true
      servers:
        - name: inventory-tools
          transport: streamable-http
          url: http://localhost:8000/mcp
        - name: local-tools
          transport: stdio
          command: python
          args: [./mcp_server.py]
    ```

=== "Markdown"

    ```markdown
    ---
    mcp:
      enabled: true
      servers:
        - name: inventory-tools
          transport: streamable-http
          url: http://localhost:8000/mcp
        - name: local-tools
          transport: stdio
          command: python
          args: [./mcp_server.py]
    ---
    ```

Use a unique `name` for each server. The `stdio` transport uses `command`, optional `args`, and optional `env`. The `streamable-http` and `sse` transports use `url`. MCP is disabled by default. Discovered MCP tools require asynchronous invocation. NFCLI chat and the Agent service `invoke` task run synchronously.

## Add A Skill

Use skills for repeatable procedures, such as deciding what evidence an interface review needs. Publish a `SKILL.md` file through File Sharing. Skills work with inline tools or shared tool imports.

=== "YAML"

    ```yaml
    skills:
      interface-review: nf://agents/skills/interface-review/SKILL.md
    ```

=== "Markdown"

    ```markdown
    ---
    skills:
      interface-review: nf://agents/skills/interface-review/SKILL.md
    ---
    ```

```markdown title="SKILL.md"
---
name: interface-review
description: Collect and report evidence for a network interface health review.
---

Use the available interface inspection tool to check the requested device and interface.
Report the operational state and any error counters shown by the device.
State which evidence could not be collected.
```

Use the same skill name in the mapping, directory, and skill frontmatter. The agent reads the skill when it is relevant.

## Configure The Agent Knowledge Base

Enable `rag` to give the agent a semantic search tool for reference material. Use UTF-8 text or Markdown sources on the machine running the agent. Relative paths resolve from the inventory directory. Each agent name gets its own index.

=== "YAML"

    ```yaml
    rag:
      enabled: true
      sources: [./runbooks]
      embeddings:
        provider: openai
        model: text-embedding-3-small
      collection: norfab
      persist_dir: ./agent-indexes
      top_k: 4
    ```

=== "Markdown"

    ```markdown
    ---
    rag:
      enabled: true
      sources: [./runbooks]
      embeddings:
        provider: openai
        model: text-embedding-3-small
      collection: norfab
      persist_dir: ./agent-indexes
      top_k: 4
    ---
    ```

RAG is disabled by default. When enabled, set `rag.embeddings.provider` to
a [LangChain embedding provider](https://reference.langchain.com/python/langchain/embeddings/base/init_embeddings)
with its integration installed, or use `openrouter`. Specify the embedding
`model` and set `base_url` for a custom endpoint. For OpenRouter embeddings, specify the
endpoint and its API key. The OpenAI example reads `OPENAI_API_KEY` from the
environment. For a custom credential in inventory, set `api_key` with an
environment reference such as `'{{ env.get("EMBEDDINGS_API_KEY") }}'`.
OpenAI-compatible endpoints that accept text input can use
`check_embedding_ctx_length: false` to send text directly.

For OpenRouter, set `OPENROUTER_API_KEY` in the environment and add these
settings to the agent profile in inventory.

```yaml
rag:
  enabled: true
  sources: [./runbooks]
  embeddings:
    provider: openrouter
    model: nvidia/nemotron-3.5-embed-1b:free
    base_url: https://openrouter.ai/api/v1
    api_key: '{{ env.get("OPENROUTER_API_KEY") }}'
    check_embedding_ctx_length: false
```

The same embedding model indexes sources and searches the collection. Results
include source citations and are limited by `top_k`. Omit `persist_dir` to
use the client or worker's default index directory.

To replace a FastEmbed index or switch embedding models, remove the old
`embed_model` setting, configure `embeddings`, and choose a new `collection`
name or an empty `persist_dir`. Keep `sources` configured and load the agent
to build a fresh collection from those documents.

## Save Conversations

Client conversations stay in memory by default. Enable SQLite to reopen them across client restarts. Agent service invocations each start a fresh conversation.

=== "YAML"

    ```yaml
    memory:
      enabled: true
      backend: sqlite
    ```

=== "Markdown"

    ```markdown
    ---
    memory:
      enabled: true
      backend: sqlite
    ---
    ```

Use `backend: buffer` for in-memory storage. Choose a distinct agent name when you want separate conversation history.

## Set Request Limits

Add limits for input length, final answer length, or the main agent's tool calls. Limits apply per request. Omitted fields leave the corresponding limit unset.

=== "YAML"

    ```yaml
    guardrails:
      max_input_chars: 4000
      max_output_chars: 2000
      max_tool_calls: 8
    ```

=== "Markdown"

    ```markdown
    ---
    guardrails:
      max_input_chars: 4000
      max_output_chars: 2000
      max_tool_calls: 8
    ---
    ```

A request that exceeds a configured limit returns an error. Set `max_tool_calls: 0` to allow no tool calls. A delegation call counts toward the main agent's limit. Calls within the delegated agent have a separate scope.

## Definition Fields

| Field | Use |
| --- | --- |
| `name` | Agent name used for directly loaded files when the call omits a name. |
| `description` | Short description of what the agent does. |
| `system_prompt` | Instructions for every request. In Markdown, use the body or the frontmatter field. Omit both to use the default network automation prompt. |
| `llm` | Model and provider settings. |
| `tools` | Discovery setting and inline NorFab tool definitions. |
| `tool_imports` | File Sharing URLs and named tool selections. |
| `skills` | Skill names and File Sharing URLs for their `SKILL.md` files. |
| `mcp` | MCP connections and tool discovery. |
| `rag` | Local document indexing and retrieval. |
| `memory` | Conversation storage. |
| `guardrails` | Per-request input, output, and tool-call limits. |
