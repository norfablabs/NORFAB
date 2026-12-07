# Validate Markdown Agent Definitions

From the repository root, prepare the development environment and run the focused checks once the feature is implemented.

```powershell
uv sync --locked --python 3.12 --extra full --extra docs
uv run pytest tests/core/test_agent.py
uv run inv checks
uv run inv docs-build
```

For worker integration, use a test broker with File Sharing, Agent and Nornir workers and a configured model. Publish the Markdown definition and the shared tool and skill files from the [spec](spec.md), plus a Jinja2 command template at the referenced URL. Configure a client profile pointing to the Markdown file and a default entry with LLM, guardrail, tool and skill values.

1. Open the profile with `client.get_agent(profile="interface-health")`. Confirm that only missing model and limit settings come from defaults. Verify that the model sees exactly the selected operational tools and the scoped skill reader.
2. Invoke the same definition with `client.run_job(service="agent", task="invoke", kwargs={"agent_file": "nf://agents/interface-health.md", "name": "interface-health", "instructions": "Check Ethernet1 on the lab switch"})`. Verify that the expected CLI command was rendered with the requested interface.
3. Use deterministic model replies for negative checks. Try an unknown selected name, an oversized input, a batch that exceeds the remaining tool allowance, and a capped stream with an oversized final answer. Expect a source-specific load error, zero calls for oversized input, zero dispatches from the rejected batch, and zero delivered answer text for the oversized stream.
4. Through both entry points, use a definition with declared skills and `tool_imports: []`. Verify that the model can proceed with its existing context or read a declared skill on demand. Verify that an undeclared path yields a tool error, unrelated harness tools are absent, and a dispatched skill read consumes the tool budget.
