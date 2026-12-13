from enum import Enum
from typing import Annotated, Any, List

from pydantic import (
    BaseModel,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
)

AgentProfileName = Annotated[
    str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9_-]+$")
]


class AgentLLMProvider(str, Enum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"
    GROQ = "groq"
    MISTRAL = "mistral"
    OPENROUTER = "openrouter"
    GOOGLE = "google"
    BEDROCK = "bedrock"


class AgentMCPTransport(str, Enum):
    STDIO = "stdio"
    SSE = "sse"
    STREAMABLE_HTTP = "streamable-http"


class AgentMemoryBackend(str, Enum):
    BUFFER = "buffer"
    SQLITE = "sqlite"


class AgentLLMConfig(BaseModel, extra="allow", use_enum_values=True):
    """LLM provider configuration for an agent profile."""

    provider: AgentLLMProvider = Field(
        AgentLLMProvider.OPENAI, description="Model provider"
    )
    model: StrictStr = Field(None, description="Model name")
    api_key: StrictStr = Field(None, description="Provider API key")
    base_url: StrictStr = Field(None, description="Provider API base URL")
    temperature: StrictFloat = Field(None, description="Sampling temperature")


class AgentMCPServerConfig(BaseModel, extra="allow", use_enum_values=True):
    """Single MCP server connection configuration."""

    name: StrictStr = Field(..., description="Unique MCP server name")
    transport: AgentMCPTransport = Field(
        AgentMCPTransport.STDIO, description="MCP transport"
    )
    command: StrictStr = Field(
        None,
        description="Executable command for stdio transport",
    )
    args: List[Any] = Field(
        None,
        description="Arguments list for the stdio command",
    )
    url: StrictStr = Field(
        None,
        description="Server URL for sse or streamable-http transport",
    )


class AgentMCPConfig(BaseModel, extra="allow"):
    """MCP server tools configuration for an agent profile."""

    enabled: StrictBool = Field(False, description="Enable MCP server tools")
    servers: List[AgentMCPServerConfig] = Field(
        None,
        description="List of MCP server definitions",
    )


class AgentEmbeddingsConfig(BaseModel, extra="allow"):
    """Embedding provider settings independent of the chat model."""

    provider: StrictStr = Field(description="Embedding provider")
    model: StrictStr = Field(description="Embedding model name")
    api_key: StrictStr = Field(None, description="Provider API key")
    base_url: StrictStr = Field(None, description="Provider API base URL")


class AgentRAGConfig(BaseModel, extra="forbid"):
    """RAG knowledge base configuration for an agent profile."""

    enabled: StrictBool = Field(False, description="Enable RAG knowledge base tool")
    embeddings: AgentEmbeddingsConfig = Field(
        None, description="Embedding settings required when RAG is enabled"
    )
    collection: StrictStr = Field("norfab", description="Vector collection name")
    persist_dir: StrictStr = Field(
        None,
        description="Parent directory for agent vector stores",
    )
    top_k: StrictInt = Field(4, description="Number of documents to retrieve")
    sources: List[StrictStr] = Field(
        None,
        description="List of file paths or directories to index into the knowledge base",
    )


class AgentMemoryConfig(BaseModel, extra="allow", use_enum_values=True):
    """Conversation memory configuration for an agent profile."""

    enabled: StrictBool = Field(False, description="Enable conversation memory")
    backend: AgentMemoryBackend = Field(
        AgentMemoryBackend.BUFFER, description="Conversation storage backend"
    )


class AgentTaskBinding(BaseModel, extra="allow"):
    service: StrictStr | None = Field(None, description="Target NorFab service")
    task: StrictStr = Field(description="Target task name")
    kwargs: dict = Field(default={}, description="Fixed task arguments")
    job_data: list[StrictStr] = Field(
        default=[], description="Inputs routed to job data"
    )


class AgentTool(BaseModel, extra="allow"):
    description: StrictStr = Field(description="Tool purpose for the model")
    input_schema: dict = Field(default={}, description="Tool argument schema")
    norfab: AgentTaskBinding = Field(description="NorFab task binding")


class AgentToolImport(BaseModel, extra="forbid"):
    source: StrictStr = Field(alias="from", description="Shared tool definition URL")
    select: list[StrictStr] = Field(description="Tool names to import")


class AgentToolAction(str, Enum):
    ALLOW = "allow"
    REJECT = "reject"


class AgentServiceRule(BaseModel, extra="forbid", use_enum_values=True):
    service: StrictStr = Field("*", description="Service pattern")
    tasks: list[StrictStr] = Field(["*"], description="Task patterns")
    action: AgentToolAction = Field(AgentToolAction.ALLOW, description="Rule action")


class AgentTools(BaseModel, extra="allow"):
    # Keep policy rules typed while allowing named tool keys beside them.
    norfab_services: list[AgentServiceRule] = Field(
        [], description="Service task rules"
    )


class AgentGuardrails(BaseModel, extra="forbid"):
    max_input_chars: StrictInt = Field(
        default=None, description="Maximum request characters"
    )
    max_output_chars: StrictInt = Field(
        default=None, description="Maximum final answer characters"
    )
    max_tool_calls: StrictInt = Field(
        default=None, description="Maximum tool calls per request"
    )


class AgentDefinition(BaseModel, extra="forbid"):
    name: StrictStr = Field("", description="Agent name")
    description: StrictStr = Field("", description="Agent purpose")
    system_prompt: StrictStr = Field("", description="System instructions")
    llm: AgentLLMConfig = Field(AgentLLMConfig(), description="Model settings")
    tools: AgentTools = Field(
        AgentTools(), description="Inline tools and discovery settings"
    )
    mcp: AgentMCPConfig = Field(AgentMCPConfig(), description="MCP tool settings")
    rag: AgentRAGConfig = Field(AgentRAGConfig(), description="Knowledge base settings")
    memory: AgentMemoryConfig = Field(
        AgentMemoryConfig(), description="Conversation storage settings"
    )
    tool_imports: list[AgentToolImport] = Field(
        default=[], description="Shared tool selections"
    )
    guardrails: AgentGuardrails = Field(None, description="Request limits")
    skills: dict[
        Annotated[StrictStr, Field(pattern=r"^[a-zA-Z0-9_-]+$")], StrictStr
    ] = Field(default={}, description="Skill names and file URLs")


class AgentProfile(AgentDefinition):
    """Named client profile with an optional definition file."""

    from_yaml_file: StrictStr = Field(None, description="Local YAML definition path")
    from_markdown_file: StrictStr = Field(
        None, description="Local Markdown definition path"
    )
