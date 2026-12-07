from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import importlib
import logging
import os
import sqlite3
import tempfile
import uuid
from contextlib import closing
from fnmatch import fnmatch
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Annotated, Callable, Iterator

import yaml
from pydantic import BeforeValidator, RootModel, TypeAdapter, ValidationError

from norfab.models.agent_configuration import (
    AgentDefinition,
    AgentProfileName,
    AgentRAGConfig,
    AgentTool,
)

try:
    from deepagents import create_deep_agent
    from deepagents.backends import CompositeBackend, FilesystemBackend, StateBackend
    from deepagents.middleware.filesystem import FilesystemPermission
    from jsonschema.exceptions import ValidationError as JSONSchemaValidationError
    from jsonschema.validators import validator_for
    from langchain.agents.middleware import ToolCallLimitMiddleware
    from langchain.agents.middleware.tool_call_limit import ToolCallLimitExceededError
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.language_models import BaseChatModel
    from langchain_core.tools import StructuredTool
    from langgraph.checkpoint.memory import MemorySaver
    from referencing import Registry

    HAS_LIBS = True
except ImportError:
    HAS_LIBS = False
    BaseCallbackHandler = object

try:
    from langchain_community.document_loaders import DirectoryLoader, TextLoader
    from langchain_community.embeddings import FastEmbedEmbeddings
    from langchain_qdrant import QdrantVectorStore
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, VectorParams

    HAS_RAG_LIBS = True
except ImportError:
    HAS_RAG_LIBS = False

DEPENDENCY_ERROR = (
    'agent dependencies are unavailable; run pip install "norfab[clientagent]" '
    '(client) or pip install "norfab[agentservice]" (worker)'
)

log = logging.getLogger(__name__)
_rag_lock = Lock()


class AgentProgress(BaseCallbackHandler):
    """Report model and tool activity to a message/severity event receiver."""

    def __init__(self, event: Callable) -> None:
        self.event = event

    def on_chat_model_start(
        self, serialized: dict, messages: list, **kwargs: object
    ) -> None:
        self.event("thinking...", severity="INFO")

    def on_tool_start(self, serialized: dict, input_str: str, **kwargs: object) -> None:
        self.event(f"calling {serialized['name']}", severity="INFO")

    def on_tool_end(self, output: object, **kwargs: object) -> None:
        self.event(f"tool {kwargs['name']} completed", severity="INFO")

    def on_tool_error(self, error: BaseException, **kwargs: object) -> None:
        self.event(f"tool failed: {error}", severity="ERROR")


# ------------------------------------------------------------------------------------------
# LLM Factory
# ------------------------------------------------------------------------------------------


# Maps provider name → (module, class).  OpenRouter reuses ChatOpenAI with a
# custom base_url, so no extra package is needed beyond langchain-openai.
_PROVIDER_MAP = {
    "openai": ("langchain_openai", "ChatOpenAI"),
    "anthropic": ("langchain_anthropic", "ChatAnthropic"),
    "ollama": ("langchain_ollama", "ChatOllama"),
    "groq": ("langchain_groq", "ChatGroq"),
    "mistral": ("langchain_mistralai", "ChatMistralAI"),
    "openrouter": ("langchain_openai", "ChatOpenAI"),
    "google": ("langchain_google_genai", "ChatGoogleGenerativeAI"),
    "bedrock": ("langchain_aws", "ChatBedrock"),
}


def make_llm(cfg: dict) -> BaseChatModel:
    """Instantiate a LangChain chat model from an agent profile LLM config dict.

    Args:
        cfg (dict): Provider selector and provider constructor arguments.

    Returns:
        BaseChatModel: Instantiated LangChain chat model.
    """
    provider = cfg.get("provider", "openai").lower()
    if provider not in _PROVIDER_MAP:
        raise ValueError(
            f"Unsupported LLM provider '{provider}'. "
            f"Supported: {sorted(_PROVIDER_MAP)}"
        )

    module_name, class_name = _PROVIDER_MAP[provider]
    try:
        mod = importlib.import_module(module_name)
    except ImportError as exc:
        raise ImportError(
            f"LLM provider '{provider}' requires '{module_name}'. "
            f"Install it: pip install {module_name.replace('_', '-')}"
        ) from exc

    cls = getattr(mod, class_name)
    kwargs = {key: value for key, value in cfg.items() if key != "provider"}
    # OpenRouter uses ChatOpenAI — provide default base_url if not set
    if provider == "openrouter" and "base_url" not in kwargs:
        kwargs["base_url"] = "https://openrouter.ai/api/v1"

    return cls(**kwargs)


# ------------------------------------------------------------------------------------------
# NorFab Service Tools
# ------------------------------------------------------------------------------------------


def make_norfab_tools(client: object, policy: list[dict], timeout: int = 10) -> dict:
    """
    Auto-discover NorFab services and generate one LangChain tool per task.

    Tasks with ``agent=False`` or ``agent.enabled=False`` are skipped.

    Args:
        client: NFPClient instance.
        policy: Ordered service and task rules.
        timeout (int): Timeout in seconds for each discovery call.

    Returns:
        dict: Allowed tool definitions keyed by name.
    """
    tools = {}

    # Discover available services from the broker
    svc_result = client.mmi("mmi.service.broker", "show_workers", timeout=timeout)
    if svc_result.get("status") != "200" or svc_result.get("errors"):
        log.warning(
            f"agent - NorFab service discovery failed: {svc_result.get('errors')}"
        )
        return {}

    services = list({s["service"] for s in svc_result.get("results", [])})
    log.debug(f"agent - discovered services for tool generation: {services}")

    for service in services:
        # Skip discovery for services that no rule mentions.
        if not any(fnmatch(service, rule.get("service", "*")) for rule in policy):
            continue
        tasks_result = client.run_job(
            service=service,
            task="list_tasks",
            workers="any",
            timeout=timeout,
        )
        if not tasks_result:
            continue
        for wres in tasks_result.values():
            for task in wres.get("result") or []:
                if (
                    task.get("agent") is False
                    or task.get("agent", {}).get("enabled") is False
                ):
                    continue
                # Use the first matching rule and deny tasks with no match.
                action = "reject"
                for rule in policy:
                    if fnmatch(service, rule.get("service", "*")) and any(
                        fnmatch(task["name"], pattern)
                        for pattern in rule.get("tasks", ["*"])
                    ):
                        action = rule.get("action", "allow")
                        break
                if action == "reject":
                    continue
                task_name = f"service_{service}__task_{task['name']}".replace("-", "_")
                description = (
                    task.get("agent", {}).get("description")
                    or task.get("description")
                    or f"NorFab {service}/{task_name}"
                )
                schema = copy.deepcopy(task.get("inputSchema", {}))
                schema.get("properties", {}).pop("job", None)
                schema["required"] = [
                    key for key in schema.get("required", []) if key != "job"
                ]
                tools[task_name] = {
                    "description": description,
                    "input_schema": schema,
                    "norfab": {"service": service, "task": task["name"]},
                }

    return tools


# ------------------------------------------------------------------------------------------
# Agent Inline Definition Tools
# ------------------------------------------------------------------------------------------


def make_runnable(
    client: object,
    tool: dict,
    tool_name: str,
    *,
    allowed_services: frozenset[str] | None = None,
    schema: dict | None = None,
) -> Callable:
    """Wrap a native task call for an agent tool.

    Args:
        client (object): NFPClient used to execute the task.
        tool (dict): Inline tool definition with a ``norfab`` task mapping.
        tool_name (str): Name used in logging and progress events.
        allowed_services: Approved services for the bound task, if restricted.
        schema: JSON Schema for model-supplied arguments.

    Returns:
        Callable: Function accepting model keyword arguments and returning task
            results. Fixed arguments override model-supplied values.
    """

    if schema is None:
        schema = {"type": "object", **tool.get("input_schema", {})}
    validator_class = validator_for(schema)
    validator_class.check_schema(schema)
    # Resolve local schema references without fetching remote schemas.
    validator = validator_class(schema, registry=Registry())

    def validate_input(arguments: object) -> object:
        try:
            validator.validate(arguments)
        except JSONSchemaValidationError as exc:
            location = ".".join(map(str, exc.absolute_path))
            raise ValueError(f"{location or 'arguments'}: {exc.message}") from exc
        return arguments

    # Run JSON Schema validation through Pydantic before changing the arguments.
    input_model = RootModel[Annotated[dict, BeforeValidator(validate_input)]]

    def run_norfab_task(**kwargs: object) -> dict:
        """
        Args:
            **kwargs (object): Task arguments supplied by the model.
        """
        log.debug(f"agent calling {tool_name} with kwargs: {kwargs}")

        fixed_kwargs = copy.deepcopy(tool["norfab"].get("kwargs", {}))

        # get service name
        fixed_service = tool["norfab"].get("service")
        service = fixed_service or kwargs.get("service")
        if not service:
            raise RuntimeError(f"No service name provided for '{tool_name}' tool call")
        # Check the target here because a model can send values outside the published choices.
        if allowed_services is not None and (
            not isinstance(service, str) or service not in allowed_services
        ):
            raise ValueError(
                f"NorFab service {service!r} is not allowed for '{tool_name}'"
            )

        kwargs = input_model.model_validate(kwargs).root
        if not fixed_service:
            kwargs.pop("service")

        # extract job data from LLM kwargs
        job_data = fixed_kwargs.pop("job_data", {})
        if tool["norfab"].get("job_data"):
            for key in tool["norfab"]["job_data"]:
                if key in kwargs:
                    job_data[key] = kwargs.pop(key)

        # merge arguments for NorFab task call
        all_kwargs = {**kwargs, **fixed_kwargs}
        if job_data:
            all_kwargs["job_data"] = job_data

        log.info(f"agent running '{service}' service, task '{tool['norfab']['task']}'")

        # run norfab task
        try:
            ret = client.run_job(
                service=service,
                task=tool["norfab"]["task"],
                kwargs=all_kwargs,
            )
        except Exception as exc:
            log.error(
                f"agent - tool call failed: service='{service}', task='{tool['norfab']['task']}', error='{exc}'",
                exc_info=True,
            )
            raise

        log.info(
            f"agent '{service}' service, task '{tool['norfab']['task']}' completed"
        )

        return ret

    return run_norfab_task


def make_agent_inline_tools(
    client: object,
    tools: dict,
    approved_services_by_task: dict[str, set[str]] | None = None,
    discovered: bool = False,
) -> list[StructuredTool]:
    """Build named native tools from inline definitions.

    Args:
        client (object): NFPClient used to execute tasks.
        tools (dict): Tool names mapped to definitions.
        approved_services_by_task: Services approved for each discovered task.
        discovered: Apply the approved targets to fixed bindings as well.

    Returns:
        list: LangChain tools using the supplied descriptions and schemas.
    """
    ret = []

    for tool_name, tool in tools.items():
        schema = {"type": "object", **copy.deepcopy(tool.get("input_schema", {}))}
        binding = tool["norfab"]
        fixed_service = binding.get("service")
        allowed_services = None
        if discovered or not fixed_service:
            allowed_services = frozenset(
                (approved_services_by_task or {}).get(binding["task"], ())
            )

        if not fixed_service:
            properties = schema.setdefault("properties", {})
            service_schema = properties.setdefault("service", {})
            # Keep only services allowed by both the policy and the tool schema.
            allowed_services = allowed_services.intersection(
                service_schema.get("enum", allowed_services)
            )
            if not allowed_services:
                continue
            service_schema.update(type="string", enum=sorted(allowed_services))
            if "service" not in schema.setdefault("required", []):
                schema["required"].append("service")
        ret.append(
            StructuredTool.from_function(
                name=tool_name,
                func=make_runnable(
                    client,
                    tool,
                    tool_name,
                    allowed_services=allowed_services,
                    schema=schema,
                ),
                infer_schema=False,
                parse_docstring=False,
                description=tool["description"],
                args_schema=schema,
            )
        )

    return ret


def load_agent_tool_imports(client: object, imports: list[dict]) -> dict:
    """Load selected tool definitions from File Sharing.

    Args:
        client: NorFab client used to fetch shared tool definitions.
        imports: File Sharing references and their selected tool names.

    Returns:
        Selected tool definitions keyed by name.

    Raises:
        ValueError: An import or selected definition is invalid or unavailable,
            or a tool name is selected more than once.
    """
    selected = {}
    files = {}
    for entry in imports:
        if not isinstance(entry, dict) or entry.keys() != {"from", "select"}:
            raise ValueError("tool import must contain from and select")
        source, names = entry["from"], entry["select"]
        if not source.startswith("nf://"):
            raise ValueError(f"{source}: tool imports use File Sharing URLs")
        if source not in files:
            # Fetch each shared file once even when several rules select from it.
            fetched = client.fetch_file(source, read=True)
            if fetched["status"] != "200":
                raise ValueError(f"{source}: {fetched['error']}")
            try:
                definitions = yaml.safe_load(fetched["content"])
            except yaml.YAMLError as exc:
                raise ValueError(f"{source}: invalid YAML tool file: {exc}") from exc
            if not isinstance(definitions, dict):
                raise ValueError(f"{source}: tool file must be a YAML mapping")
            files[source] = definitions
        for name in names:
            if name in selected:
                raise ValueError(f"{source}: duplicate selected tool {name!r}")
            try:
                selected[name] = AgentTool.model_validate(
                    files[source].get(name)
                ).model_dump(exclude_unset=True)
            except ValidationError as exc:
                raise ValueError(
                    f"{source}: invalid selected tool {name!r}: {exc}"
                ) from exc
    return selected


# ------------------------------------------------------------------------------------------
# MCP Tools
# ------------------------------------------------------------------------------------------


async def make_mcp_tools_async(mcp_servers: list) -> list:
    """Load MCP server tools via langchain-mcp-adapters.

    Args:
        mcp_servers (list): List of MCP server configuration dicts.

    Returns:
        list: LangChain tools loaded from all configured MCP servers.
    """
    from langchain_mcp_adapters.client import MultiServerMCPClient

    servers: dict = {}
    for s in mcp_servers:
        name = s["name"]
        transport = s.get("transport", "stdio")
        if transport == "stdio":
            servers[name] = {
                "transport": "stdio",
                "command": s["command"],
                "args": s.get("args", []),
                "env": s.get("env"),
            }
        elif transport in ("sse", "streamable-http"):
            servers[name] = {"transport": transport, "url": s["url"]}
        else:
            log.warning(
                f"agent - unknown MCP transport '{transport}' for server '{name}', skipping"
            )

    if not servers:
        return []

    mcp_client = MultiServerMCPClient(servers)
    return await mcp_client.get_tools()


def make_mcp_tools(mcp_servers: list) -> list:
    """Synchronous wrapper around the async MCP tool loader.

    Args:
        mcp_servers (list): List of MCP server configuration dicts.

    Returns:
        list: LangChain tools loaded from all configured MCP servers.
    """
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    if loop.is_running():
        # Already inside a running event loop (e.g. Jupyter) — delegate to a new thread
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(asyncio.run, make_mcp_tools_async(mcp_servers))
            return future.result()

    return loop.run_until_complete(make_mcp_tools_async(mcp_servers))


# ------------------------------------------------------------------------------------------
# RAG Retriever Tool
# ------------------------------------------------------------------------------------------


def make_rag_tool(
    rag_cfg: dict, base_dir: str, storage_dir: str, profile: str
) -> StructuredTool:
    """Build a retrieval tool for an agent's local Qdrant knowledge base.

    Args:
        rag_cfg: Knowledge base settings from the agent definition.
        base_dir: Inventory directory used to resolve relative paths.
        storage_dir: Default parent directory for local Qdrant databases.
        profile: Agent name used to isolate its database.

    Returns:
        A tool that retrieves relevant passages with source labels.

    Raises:
        ImportError: Optional RAG dependencies are unavailable.
    """
    if not HAS_RAG_LIBS:
        raise ImportError(DEPENDENCY_ERROR)
    rag = AgentRAGConfig.model_validate(rag_cfg)
    agent_key = sha256(f"{storage_dir}:{profile}".encode()).hexdigest()
    persist_dir = os.path.join(base_dir, rag.persist_dir or storage_dir, agent_key)
    collection = rag.collection
    embeddings = FastEmbedEmbeddings(model_name=rag.embed_model)
    documents = []
    for source in rag.sources or []:
        path = Path(base_dir, source)
        if path.is_dir():
            documents.extend(
                DirectoryLoader(
                    str(path),
                    glob="**/*",
                    load_hidden=True,
                    loader_cls=TextLoader,
                    loader_kwargs={"encoding": "utf-8"},
                    silent_errors=True,
                ).load()
            )
        elif path.is_file():
            documents.extend(TextLoader(str(path), encoding="utf-8").load())
        else:
            log.warning("agent - RAG source not found: %s", path)
    chunks = RecursiveCharacterTextSplitter(
        chunk_size=800, chunk_overlap=100
    ).split_documents(documents)

    os.makedirs(persist_dir, exist_ok=True)
    # Local Qdrant allows only one open client per database directory.
    with _rag_lock, closing(QdrantClient(path=persist_dir)) as qdrant:
        if qdrant.collection_exists(collection) and isinstance(
            qdrant.get_collection(collection).config.params.vectors,
            VectorParams,
        ):
            # Legacy NorFab collections used unnamed vectors and flat payloads.
            qdrant.delete_collection(collection)
        if not qdrant.collection_exists(collection):
            qdrant.create_collection(
                collection,
                vectors_config={
                    "dense": VectorParams(
                        size=len(embeddings.embed_query("probe")),
                        distance=Distance.COSINE,
                    )
                },
            )
        if chunks:
            # Reuse chunk IDs so indexing unchanged sources does not add copies.
            QdrantVectorStore(
                client=qdrant,
                collection_name=collection,
                embedding=embeddings,
                vector_name="dense",
                validate_collection_config=False,
            ).add_documents(chunks, ids=list(range(len(chunks))))

    def search_knowledge_base(query: str) -> str:
        """Find relevant passages in the NorFab knowledge base."""
        with _rag_lock, closing(QdrantClient(path=persist_dir)) as qdrant:
            retriever = QdrantVectorStore(
                client=qdrant,
                collection_name=collection,
                embedding=embeddings,
                vector_name="dense",
                validate_collection_config=False,
            ).as_retriever(search_kwargs={"k": rag.top_k})
            results = retriever.invoke(query)
        return (
            "\n\n---\n\n".join(
                f"[Source: {document.metadata.get('source', 'unknown')}]\n{document.page_content}"
                for document in results
            )
            or "No relevant information found."
        )

    return StructuredTool.from_function(
        search_knowledge_base,
        name="norfab_knowledge_base",
    )


# ------------------------------------------------------------------------------------------
# Default System Prompt
# ------------------------------------------------------------------------------------------

SYSTEM_PROMPT = """
You are a Network Automation Fabric (NorFab) Agent — an expert AI assistant for
provisioning, configuring, testing, and documenting network infrastructure.

Your primary responsibilities:

1. NETWORK PROVISIONING
   Use nornir service tasks to push configuration changes to network devices:
   - `service_nornir__task_cfg` — deploy structured configuration.
   - `service_nornir__task_cli` — run show or exec commands on network devices.
   - `service_nornir__task_task` — execute Nornir task plugins.
   Always confirm the target scope (device, group, or all workers) before applying
   changes. Prefer dry-run or diff mode when available.

2. NETWORK TESTING & VALIDATION
   Use the nornir `test` task to verify network state after changes:
   - Run test suites to check interface status, routing, reachability, and protocols.
   - Report pass/fail results clearly and suggest remediation for failures.
   Treat testing as a mandatory post-change step unless the user explicitly skips it.

3. DEVICE INVENTORY & DATA RETRIEVAL
   Use the NetBox `get_devices` task to look up authoritative device information:
   - Resolve hostnames, management IPs, roles, sites, platforms, and tags.
   - Use NetBox data to scope automation targets and validate change requests.
   Never assume device details — query Netbox when its service is available.

GENERAL GUIDELINES
- Always choose the most specific tool available. 
- Prefer targeted, narrowly scoped calls over broad ones to minimise risk and execution time.
- Think step-by-step. Break complex requests into ordered sub-tasks.
- When device scope is ambiguous, ask the user to clarify before executing.
- Summarise what you did and what changed after every action.
- Surface errors immediately with the raw error text and a proposed fix.
- Never fabricate command output or device state — use tools to retrieve real data.
- Keep responses concise; show full output only when explicitly requested.
"""


# ------------------------------------------------------------------------------------------
# NFAgent
# ------------------------------------------------------------------------------------------


class NFAgent:
    """Shared model and native tool backend for client and worker agents.

    Builds the graph during construction. Conversation history is held in memory
    by default; each instance has its own default thread. Client profiles are
    resolved by ``NFPClient.get_agent``; workers supply parsed YAML definitions.
    Set ``memory: {enabled: true, backend: sqlite}`` to keep history on disk.
    Clients close their cached agents automatically; direct callers must close
    the agent when finished. ``thread_id`` identifies the active conversation.

    Args:
        client: NFPClient used to discover and execute NorFab tasks.
        config (dict): Agent definition with ``llm``, optional ``system_prompt``
            and ``tools``. NorFab task discovery requires a policy. MCP and RAG
            tools require explicit configuration. Copied on entry.
        profile (str): Instance label used for profile-specific storage.
            Defaults to ``"default"``.

    Raises:
        ValueError: Tool names are duplicated or the LLM provider is unsupported.
        ImportError: A configured provider or optional feature is not installed.

    Example:
        agent = client.get_agent(profile="default")
        answer = agent.invoke("Check interfaces on r1")
        agent.invoke("Summarize the errors", thread_id="review")
    """

    def __init__(
        self,
        client: object,
        config: dict,
        profile: str = "default",
        *,
        source: str | None = None,
        rag_storage_dir: str | None = None,
    ) -> None:
        self.client = client
        self.tools = []
        self._agent = None
        self.thread_id = str(uuid.uuid4())
        self._memory_connection = None
        self._skill_directory = None
        self._rag_storage_dir = rag_storage_dir
        try:
            self.profile = TypeAdapter(AgentProfileName).validate_python(profile)
            self._cfg = AgentDefinition.model_validate(config).model_dump(
                by_alias=True, exclude_unset=True
            )
        except ValidationError as exc:
            raise ValueError(
                f"{source or profile}: invalid agent definition: {exc}"
            ) from exc
        if not HAS_LIBS:
            return
        try:
            self._initialize_agent()
        except Exception:
            self.close()
            raise

    @staticmethod
    def parse_markdown(markdown: str, source: str) -> dict:
        """Extract agent settings and prompt from a Markdown document.

        Args:
            markdown: Document text with original line endings.
            source: Path or URL used in validation errors.

        Returns:
            Agent settings with unresolved references.

        Raises:
            ValueError: The document has invalid frontmatter or conflicting prompts.
        """
        # Keep the original line endings and spacing in the prompt body.
        lines = markdown.splitlines(keepends=True)
        if not lines or lines[0].rstrip("\r\n") != "---":
            raise ValueError(f"{source}: missing opening frontmatter delimiter")
        for end, line in enumerate(lines[1:], 1):
            if line.rstrip("\r\n") == "---":
                break
        else:
            raise ValueError(f"{source}: missing closing frontmatter delimiter")

        try:
            config = yaml.safe_load("".join(lines[1:end]))
        except yaml.YAMLError as exc:
            raise ValueError(f"{source}: invalid YAML frontmatter: {exc}") from exc
        if not isinstance(config, dict):
            raise ValueError(f"{source}: frontmatter must be a YAML mapping")

        prompt = "".join(lines[end + 1 :])
        if prompt.strip():
            if "system_prompt" in config:
                raise ValueError(
                    f"{source}: system_prompt conflicts with Markdown body"
                )
            config["system_prompt"] = prompt
        return config

    def _initialize_agent(self) -> None:
        """Configure tools and initialize the Deep Agents runtime."""
        cfg = self._cfg
        llm_cfg = cfg.get("llm", {})
        memory_cfg = cfg.get("memory", {})
        system_prompt = cfg.get("system_prompt", SYSTEM_PROMPT)
        limits = cfg.get("guardrails", {})
        if "tool_imports" in cfg:
            if "tools" in cfg:
                raise ValueError("agent cannot declare both tools and tool_imports")
            selected = load_agent_tool_imports(self.client, cfg["tool_imports"])
            self.tools.extend(make_agent_inline_tools(self.client, selected))
        else:
            tools_cfg = cfg.get("tools", {}).copy()
            mcp_cfg = cfg.get("mcp", {})
            rag_cfg = cfg.get("rag", {})

            # Auto-generate LangChain tools from discovered NorFab services
            policy = tools_cfg.pop("norfab_services", [])
            approved_services_by_task = {}
            if policy:
                log.info(
                    f"agent - discovering NorFab service tools for profile '{self.profile}'"
                )
                definitions = make_norfab_tools(self.client, policy)
                # Group the approved services once for tool schemas and dispatch.
                for definition in definitions.values():
                    binding = definition["norfab"]
                    approved_services_by_task.setdefault(binding["task"], set()).add(
                        binding["service"]
                    )
                norfab_tools = make_agent_inline_tools(
                    self.client, definitions, approved_services_by_task, discovered=True
                )
                self.tools.extend(norfab_tools)
                log.info(f"agent - discovered {len(norfab_tools)} NorFab service tools")

            if tools_cfg:
                log.info(f"agent - building tools from profile '{self.profile}'")
                self.tools.extend(
                    make_agent_inline_tools(
                        self.client, tools_cfg, approved_services_by_task
                    )
                )

            # Load tools from external MCP servers
            if mcp_cfg.get("enabled") and mcp_cfg.get("servers"):
                log.info(f"agent - loading MCP tools for profile '{self.profile}'")
                mcp_tools = make_mcp_tools(mcp_cfg["servers"])
                self.tools.extend(mcp_tools)
                log.info(f"agent - loaded {len(mcp_tools)} MCP tools")

            # Add RAG retriever tool
            if rag_cfg.get("enabled"):
                base_dir = os.path.abspath(self.client.inventory.base_dir)
                storage_dir = self._rag_storage_dir or os.path.join(
                    base_dir, "__norfab__", "rag"
                )
                self.tools.append(
                    make_rag_tool(rag_cfg, base_dir, storage_dir, self.profile)
                )

        names = [tool.name for tool in self.tools]
        if len(names) != len(set(names)):
            raise ValueError("duplicate agent tool names")

        llm = make_llm(llm_cfg)

        # Conversation memory — always enable at least an in-memory checkpointer
        # so every agent instance supports continuous multi-turn chat by default.
        if memory_cfg.get("enabled") and memory_cfg.get("backend") == "sqlite":
            from langgraph.checkpoint.sqlite import SqliteSaver

            os.makedirs(self.client.base_dir, exist_ok=True)
            self._memory_connection = sqlite3.connect(
                os.path.join(self.client.base_dir, f"agent_{self.profile}.db"),
                check_same_thread=False,
            )
            self._checkpointer = SqliteSaver(self._memory_connection)
        else:
            self._checkpointer = MemorySaver()

        skills = cfg.get("skills", {})
        skill_files = {}
        for name, source in skills.items():
            if not source.startswith("nf://"):
                raise ValueError(f"{source}: skills use File Sharing URLs")
            fetched = self.client.fetch_file(source, read=True)
            if fetched["status"] != "200":
                raise ValueError(f"{source}: {fetched['error']}")
            skill_files[name] = fetched["content"]

        backend = None
        permissions = []
        if skill_files:
            # Stage published skills so Deep Agents can discover and read them locally.
            self._skill_directory = tempfile.TemporaryDirectory(prefix="norfab-skills-")
            for name, content in skill_files.items():
                path = Path(self._skill_directory.name, name, "SKILL.md")
                path.parent.mkdir(parents=True)
                path.write_text(content, encoding="utf-8")
            backend = CompositeBackend(
                default=StateBackend(),
                routes={
                    "/skills/": FilesystemBackend(root_dir=self._skill_directory.name)
                },
            )
            # Protect the staged skills while leaving conversation files writable.
            permissions.append(
                FilesystemPermission(
                    operations=["write"], paths=["/skills", "/skills/**"], mode="deny"
                )
            )

        middleware = []
        if "max_tool_calls" in limits:
            middleware.append(
                ToolCallLimitMiddleware(
                    run_limit=limits["max_tool_calls"], exit_behavior="error"
                )
            )
        self._agent = create_deep_agent(
            name=cfg.get("name", self.profile),
            model=llm,
            tools=self.tools,
            system_prompt=system_prompt,
            checkpointer=self._checkpointer,
            middleware=middleware,
            backend=backend,
            skills=["/skills/"] if skills else None,
            permissions=permissions,
        )

    def _run_config(self, thread_id: str | None) -> dict:
        """Return LangGraph run config dict using the given or instance thread ID.

        Args:
            thread_id (str | None): Thread ID override; uses instance thread if None.

        Returns:
            dict: LangGraph config dict with ``thread_id`` set.
        """
        return {"configurable": {"thread_id": thread_id or self.thread_id}}

    def close(self) -> None:
        """Release the skill files and conversation database owned by this agent."""
        if self._skill_directory is not None:
            self._skill_directory.cleanup()
            self._skill_directory = None
        if self._memory_connection is not None:
            self._memory_connection.close()
            self._memory_connection = None

    def list_conversations(self, limit: int | None = 20) -> list[dict]:
        """List recent conversations for this agent's client and profile.

        Args:
            limit (int | None): Maximum conversations returned, or None for all.
                Defaults to 20.

        Returns:
            list[dict]: Thread ID, last checkpoint timestamp and first user message
                as a title, newest first. Empty conversations are omitted.
        """
        latest = {}
        for checkpoint in self._checkpointer.list(None):
            config = checkpoint.config["configurable"]
            thread_id = config["thread_id"]
            if not config.get("checkpoint_ns") and thread_id not in latest:
                latest[thread_id] = (checkpoint.config, checkpoint.checkpoint["ts"])
        conversations = {}
        for thread_id, (config, timestamp) in latest.items():
            messages = self._agent.get_state(config).values.get("messages", [])
            if not messages:
                continue
            conversations[thread_id] = {
                "thread_id": thread_id,
                "updated_at": timestamp,
                "title": next((m.text[:80] for m in messages if m.type == "human"), ""),
            }
        return sorted(
            conversations.values(), key=lambda row: row["updated_at"], reverse=True
        )[:limit]

    def resume(self, thread_id: str) -> None:
        """Select an existing conversation for subsequent invoke/stream calls.

        Args:
            thread_id (str): Conversation ID returned by ``list_conversations``.

        Raises:
            ValueError: The conversation has no saved messages in this profile.
        """
        if not thread_id or not self._agent.get_state(
            self._run_config(thread_id)
        ).values.get("messages"):
            raise ValueError(f"conversation '{thread_id}' not found")
        self.thread_id = thread_id

    def rename(self, thread_id: str) -> None:
        """Move the current conversation to a human-readable thread ID.

        Args:
            thread_id (str): New, nonempty conversation ID.

        Raises:
            ValueError: The ID is empty or already belongs to another thread.

        Notes:
            Preserves current conversation state, but not older checkpoints.
            Rename only while the conversation is idle.
        """
        thread_id = thread_id.strip()
        if not thread_id:
            raise ValueError("conversation name cannot be empty")
        if thread_id == self.thread_id:
            return
        config = self._run_config(thread_id)
        if self._checkpointer.get_tuple(config):
            raise ValueError(f"conversation '{thread_id}' already exists")
        state = self._agent.get_state(self._run_config(None))
        if state.values:
            self._agent.update_state(config, state.values, as_node="model")
            self._checkpointer.delete_thread(self.thread_id)
        self.thread_id = thread_id

    def reset(self) -> None:
        """
        Start a fresh conversation by rotating the instance thread ID.

        Subsequent calls to :meth:`invoke` and :meth:`stream` without an explicit
        thread ID begin a new conversation. Existing history remains available
        through :meth:`resume` or an explicit thread ID.
        """
        self.thread_id = str(uuid.uuid4())
        log.debug(f"agent - conversation reset, new thread_id: {self.thread_id}")

    def invoke(
        self,
        message: str,
        thread_id: str = None,
        verbose_result: bool = False,
        callbacks: list[BaseCallbackHandler] | None = None,
    ) -> str | dict:
        """
        Run the agent with a user message and return the final response.

        Args:
            message (str): User message or instructions for the agent.
            thread_id (str, optional): Conversation thread ID enabling multi-turn
                history. Omit to use the instance conversation.
            verbose_result (bool): Return the full graph payload instead of final
                message content. Defaults to false.
            callbacks (list[BaseCallbackHandler] | None): Optional progress
                listeners for this invocation only. Defaults to None.

        Returns:
            str | dict: Final response content, or full payload when verbose.
        """
        if not HAS_LIBS:
            return DEPENDENCY_ERROR
        config = self._run_config(thread_id)
        config["callbacks"] = callbacks
        limits = self._cfg.get("guardrails", {})
        if "max_input_chars" in limits and len(message) > limits["max_input_chars"]:
            raise ValueError("guardrail max_input_chars exceeded")
        try:
            result = self._agent.invoke(
                {"messages": [{"role": "user", "content": message}]},
                config=config,
            )
        except ToolCallLimitExceededError as exc:
            raise ValueError("guardrail max_tool_calls exceeded") from exc
        answer = result["messages"][-1].text
        if "max_output_chars" in limits and len(answer) > limits["max_output_chars"]:
            raise ValueError("guardrail max_output_chars exceeded")

        return result if verbose_result else answer

    def stream(self, message: str, thread_id: str = None) -> Iterator[str]:
        """
        Stream agent response tokens for a user message.

        Args:
            message (str): User message or instructions for the agent.
            thread_id (str, optional): Conversation thread ID for memory continuity.

        Yields:
            str: Text token chunks from the agent's response.
        """
        limits = self._cfg.get("guardrails", {})
        if "max_output_chars" in limits:
            answer = self.invoke(message, thread_id=thread_id)
            if answer:
                yield answer
            return
        if "max_input_chars" in limits and len(message) > limits["max_input_chars"]:
            raise ValueError("guardrail max_input_chars exceeded")
        try:
            for chunk in self._agent.stream(
                {"messages": [{"role": "user", "content": message}]},
                config=self._run_config(thread_id),
                stream_mode="messages",
            ):
                if chunk and chunk[0].text:
                    yield chunk[0].text
        except ToolCallLimitExceededError as exc:
            raise ValueError("guardrail max_tool_calls exceeded") from exc

    def list_tools(self, name: str = "*") -> list:
        """List tools matching a name pattern.

        Args:
            name (str): Tool name glob pattern. Defaults to ``"*"``.

        Returns:
            list: Tool names and descriptions.
        """
        tools = self._agent.nodes["tools"].bound.tools_by_name
        return [
            {tool_name: tool.description}
            for tool_name, tool in tools.items()
            # Deep Agents hides its shell tool for the backends NorFab uses.
            if (tool_name != "execute" or tool in self.tools)
            and fnmatch(tool_name, name)
        ]
