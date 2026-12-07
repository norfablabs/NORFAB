# Agent Worker Inventory

Configure the model used by an agent worker, then optionally define a focused
agent for a repeated check. For chat in your local process, see
[Client Agent](../../clients/clients_agent.md).

## Worker configuration

Add the worker to your existing `inventory.yaml`:

```yaml title="inventory.yaml"
workers:
  agent-worker-1:
    - agents/common.yaml
topology:
  workers:
    - agent-worker-1
```

Choose a model that supports tool calls:

=== "Ollama"

    Run the model on an Ollama server reachable from the worker.

    ```yaml title="agents/common.yaml"
    service: agent
    default_llm:
      provider: ollama
      model: qwen3:8b
      base_url: http://127.0.0.1:11434
      temperature: 0.0
    ```

=== "OpenAI"

    Install `langchain-openai` on the worker host and set `OPENAI_API_KEY` in
    the worker's environment.

    ```yaml title="agents/common.yaml"
    service: agent
    default_llm:
      provider: openai
      model: gpt-4.1-mini
      temperature: 0.0
    ```

`default_llm` supplies the model for the default `NorFab` agent and custom
agents that omit `llm`. See the
[provider list](../../clients/define_an_agent.md#configure-the-model) for other options.

## Custom agent definitions

Enable `rag` in a definition to search local runbooks on the worker. Relative
source paths resolve from the worker's inventory directory. The worker stores
each profile's Qdrant database separately under its runtime `rag/` directory.
On first use after upgrading, the worker replaces the profile's legacy collection
and rebuilds it from its configured sources.
Set a distinct `name` in each definition to select its profile. Profile names
must contain only ASCII letters, digits, hyphens, and underscores. Definitions
loaded directly require a name in the call or in their contents.

Use `agent_file` in Python or `agent-file` in NFCLI to load a published agent
definition. See [Define An Agent](../../clients/define_an_agent.md) for YAML and
Markdown examples, shared tools, and skills.

Save the following file where your File Sharing service publishes
`nf://agents/interface_check.yaml`. It gives the agent one tool for reading
interface state, with the command fixed in the definition. Adjust the command
for your device platform.

```yaml title="agents/interface_check.yaml"
name: interface-check
system_prompt: |
  Check interfaces on the requested devices.
  Report down interfaces and error counters with supporting evidence.
  State which checks could not be completed.
tools:
  inspect_interfaces:
    description: Read interface details from selected devices.
    input_schema:
      type: object
      properties:
        FB:
          type: string
          description: Device name glob pattern.
      required: [FB]
    norfab:
      service: nornir
      task: cli
      kwargs:
        commands: show interfaces
```

Run the same check whenever needed:

=== "CLI"

    ```bash
    nf# agent invoke workers agent-worker-1 agent-file nf://agents/interface_check.yaml name interface-check instructions "Check interfaces on r1 and r2. Summarize problems by device."
    ```

=== "Python"

    ```python
    from norfab.core.nfapi import NorFab

    with NorFab(inventory="./inventory.yaml") as nf:
        client = nf.make_client()
        results = client.run_job(
            service="agent",
            task="invoke",
            workers="agent-worker-1",
            kwargs={
                "agent_file": "nf://agents/interface_check.yaml",
                "name": "interface-check",
                "instructions": (
                    "Check interfaces on r1 and r2. Summarize problems by device."
                ),
            },
        )
        for worker, response in results.items():
            print(worker, response["result"])
    ```

Use `agent_profile` to select an entry under `agent_profiles` in worker
inventory, or `agent_file` to load a published YAML or Markdown definition.
In NFCLI, use `agent-profile` or `agent-file`. Supply one selector. With
neither selector, the worker uses the built-in `NorFab` definition.

```yaml
agent_profiles:
  interface-check:
    system_prompt: Review interface health and report the evidence.
    tools:
      norfab_services:
        - service: nornir
          tasks: [cli]
```

The call's `name` takes precedence over the inventory key and the name
declared in the definition. A directly loaded definition must supply a name
in the call or in its contents. Pass the definition URL in `agent_file`.
Each invocation starts fresh; include device scope and relevant context every time.

Tool calls use the client's default worker selection. Pass device filters such as `FB` in task arguments.
