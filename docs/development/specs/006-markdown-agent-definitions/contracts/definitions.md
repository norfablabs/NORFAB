# Agent Definition Reference

- Client profiles use `from_markdown_file` or `from_yaml_file`. Named profiles inherit only `llm` and `guardrails` from the optional default settings, with local values winning on overlap.
- Worker callers keep the existing `invoke` arguments. Custom definitions use the existing `nf://` or `git://` name URL. Markdown extensions are `.md` and `.markdown`.
- Markdown begins with exact delimiter lines around a single YAML mapping. A nonblank body is the prompt and conflicts with a frontmatter `system_prompt`.
- An explicit `tool_imports` list exposes only selected names. An empty list exposes zero operational tools. Agents with declared skills also expose a built-in reader scoped to those skill documents. Shared YAML uses existing inline bindings. A definition cannot explicitly declare both imports and inline tools.
- `skills` maps names to published `SKILL.md` URLs. Skill selection supplies instructions and preserves callable tools and limits.
- Guardrail failures identify the limit through the existing error path. Over-budget batches have no dispatches from that batch and oversized answers have no delivered answer text.

See the [specification](../spec.md) for complete examples and validation rules.