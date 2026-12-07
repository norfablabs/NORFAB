---
name: sample-echo-markdown
tool_imports:
  - from: nf://agents/sample_tools.yaml
    select: [echo]
guardrails:
  max_tool_calls: 1
---

Call echo and report the result.
