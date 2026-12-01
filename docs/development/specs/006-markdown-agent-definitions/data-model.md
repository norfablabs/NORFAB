# Data Model

| Entity | Fields and lifecycle |
| --- | --- |
| Agent definition | Existing settings, optional description, prompt, imports, skills and guardrails. Markdown normalizes to a mapping in memory. |
| Tool import | File Sharing URL in `from`, nonempty exact names in `select`. Each selected name is unique across the definition. |
| Tool binding | Name, description, optional input schema, native task mapping, fixed arguments and job data keys. Reuse existing binding shape. |
| Skill | Declared name, File Sharing URL, validated metadata description and Markdown instructions. Validate once per agent construction. |
| Guardrails | Positive integer limits for submitted text, tool calls and final text. Track tool reservations independently for each invocation. |

Validate definitions and resolve references before constructing the model. Cache successful client agents using the existing profile cache. Rejected configurations must never enter that cache.