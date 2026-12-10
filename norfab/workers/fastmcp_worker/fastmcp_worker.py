import asyncio
import copy
import importlib.metadata
import logging
import os
import re
import signal
import sys
import threading
import time
from datetime import datetime
from fnmatch import fnmatch
from typing import Any, Iterator, Optional

import orjson
import uvicorn
from diskcache_community import FanoutCache, SafeDisk
from mcp import types
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.shared.exceptions import McpError
from pydantic import (
    AnyHttpUrl,
    ConfigDict,
    StrictStr,
    ValidationError,
    create_model,
)

from norfab.core.worker import Job, NFPWorker, Task
from norfab.models import Result

from .fastmcp_models import (
    BearerTokenCheckInput,
    BearerTokenDeleteInput,
    BearerTokenListInput,
    BearerTokenListResult,
    BearerTokenStoreInput,
    BoolResult,
    DiscoverInput,
    DiscoverResult,
    GetInventoryInput,
    GetInventoryResult,
    GetPromptsInput,
    GetPromptsResult,
    GetStatusInput,
    GetStatusResult,
    GetToolsInput,
    GetToolsResult,
    GetVersionInput,
    GetVersionResult,
    TaskMCPApproval,
    TaskMCPGuardrail,
    TaskMCPResultGuardrail,
)

SERVICE = "fastmcp"

log = logging.getLogger(__name__)


# Qualified labels avoid treating every public key, identifier, or digest as a secret.
CREDENTIAL_LABEL = (
    r"(?:[a-z0-9]+[_-])*"
    r"(?:(?:password|passwd|pwd)(?:[_-]?(?:confirmation|confirm|hash))?|"
    r"passphrase|passcode|psk|secret|token|credentials?|"
    r"(?:admin|db|database|key)[_-]?pass|ansible[_-](?:ssh|become)[_-]pass|"
    r"(?:access|refresh|id|auth|bearer|session|csrf|xsrf|oauth|jwt)[_-]?token|"
    r"(?:client|consumer|app|shared|chap)[_-]?secret|chap[_-]?password|"
    r"(?:api|auth|authentication|service|account|access|secret|private|shared|"
    r"signing|encryption|client|session|ssl|tls|fernet|hmac|privacy)[_-]?key(?:[_-]?id)?|"
    r"session[_-]?id|snmp[_-]?community(?:[_-]?string)?)"
)

# Defaults use the same inventory rules and execution path as custom guardrails.
BUILTIN_RESULT_GUARDRAILS = [
    {
        "service": "*",
        "task": "*",
        "type": "replace",
        "description": "Redact labelled credentials, HTTP authentication, URLs, and network secrets.",
        "match": [
            # HTTP headers can contain multiple credentials, so withhold the whole value.
            r"(?im)^([ \t]*(?:proxy-authorization|authorization|cookie|set-cookie)[ \t]*:[ \t]*)[^\r\n]+",
            r"""(?i)(\b(?:proxy[-_]?)?authorization["']?[ \t]*[:=][ \t]*["']?)(?:Bearer|Basic)[ \t]+[^\s,"';}]+""",
            # Connection strings and query parameters retain their non-secret parts.
            r"(?i)(\b[a-z][a-z0-9+.-]*://[^/\s:@]*:)[^@/\s]+(?=@)",
            r"""(?i)([?&](?:password|passwd|pwd|token|access_token|refresh_token|id_token|api[_-]?key|client_secret|secret|signature|sig|x-amz-signature|x-amz-security-token)=)[^&#\s"']+""",
            # Network configuration encryption/type markers are not the password itself.
            r"(?im)^([^\r\n]*?\b(?:password|secret|key|shared-key)[ \t]+(?:[0-9]|md5|sha|sha1|sha256|sha384|sha512|pbkdf2|cipher|irreversible-cipher)[ \t]+)\S+",
            r"(?im)^([ \t]*key-string[ \t]+(?:[0-9][ \t]+)?)\S+",
            r"(?im)^([ \t]*(?:snmp-server[ \t]+community|set[ \t]+snmp[ \t]+community|snmp-agent[ \t]+community[ \t]+(?:read|write))[ \t]+(?:(?:[0-9]|cipher|irreversible-cipher)[ \t]+)?)\S+",
            r"(?im)^([ \t]*(?:radius-server[ \t]+key|tacacs-server[ \t]+key|radius-server[ \t]+shared-key|hwtacacs-server[ \t]+shared-key|crypto[ \t]+isakmp[ \t]+key)[ \t]+(?:(?:[0-9]|cipher|irreversible-cipher)[ \t]+)?)\S+",
            r"(?im)^([ \t]*snmp-server[ \t]+user\b[^\r\n]*?\bauth[ \t]+\S+[ \t]+)\S+",
            r"(?im)^([ \t]*snmp-server[ \t]+user\b[^\r\n]*?\bpriv[ \t]+\S+(?:[ \t]+(?:128|192|256))?[ \t]+)\S+",
            # SQL accounts, XML configuration, and Docker-style base64 auth fields.
            r"""(?i)(\bidentified[ \t]+by[ \t]+["'])(?:\\.|[^"'\\\r\n])+""",
            rf"(?i)(<(?:[a-z0-9_.-]+:)?{CREDENTIAL_LABEL}(?:[ \t][^>]*)?>)[^<]+(?=</)",
            r"""(?i)(\bauth["']?[ \t]*[:=][ \t]*["']?)[A-Za-z0-9+/]{12,}={0,2}""",
            # JSON/YAML/env/CLI labels: quoted values may contain spaces and escapes.
            rf"""(?i)(\b(?:{CREDENTIAL_LABEL}|(?:proxy[-_]?)?authorization|(?:set[-_]?)?cookie)\b["'`]?[ \t]*(?:[:=][ \t]*|[ \t]+)(?:N|@)?(["'`]))(?!\[?REDACTED\b)(?:\\.|(?!\2)[^\\\r\n])+""",
            rf"""(?i)(\b{CREDENTIAL_LABEL}\b["'`]?[ \t]*(?:[:=][ \t]*|[ \t]+))(?!\[?REDACTED\b|(?:N|@)["']|(?:[0-9]|md5|sha|sha1|sha256|sha384|sha512|pbkdf2|cipher|irreversible-cipher)[ \t])[^\s,"'`;}}\]]+""",
        ],
        "replace": r"\1REDACTED",
    },
    {
        "service": "*",
        "task": "*",
        "type": "replace",
        "description": "Redact recognizable private keys, password hashes, and service tokens.",
        "match": [
            r"(?s)-----BEGIN ((?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?)-----.*?-----END \1-----",
            r"\$(?:[156]|2[aby]|y)\$[^\s:'\";]{8,}",
            r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{82,}|glpat-[A-Za-z0-9_-]{20,}|npm_[A-Za-z0-9]{36,})\b",
            r"\b(?:xox[baprs]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{20,})\b",
            r"\b(?:sk-[A-Za-z0-9_-]{20,}|[sr]k_live_[A-Za-z0-9]{16,})\b",
            r"\b(?:(?:AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16}|AIza[A-Za-z0-9_-]{35})\b",
            r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}={0,2}(?![A-Za-z0-9_-])",
        ],
        "replace": "REDACTED",
    },
    {
        "service": "*",
        "task": "*",
        "type": "characters_limit",
        "limit": 100000,
        "description": "Limit the combined MCP result to 100000 characters.",
        "message": "result omitted because the combined result exceeds 100000 characters. Configure a tools.result_guardrails characters_limit rule or set tools.disable_builtin_guardrails to true.",
    },
]


class DiskcacheBearerTokenVerifier:
    """
    MCP bearer token verifier backed by the worker diskcache token database.
    """

    def __init__(self, cache: FanoutCache, scopes: list[str] | None = None) -> None:
        self.cache = cache
        self.scopes = scopes or []

    async def verify_token(self, token: str) -> AccessToken | None:
        self.cache.expire()
        cache_key = f"bearer_token::{token}"
        token_data, expires, tag = self.cache.get(
            cache_key, default=None, expire_time=True, tag=True
        )
        if token_data is None:
            return None

        return AccessToken(
            token=token,
            client_id=token_data.get("username") or tag or "unknown",
            scopes=self.scopes,
            expires_at=int(expires) if expires is not None else None,
        )


def is_task_allowed_by_policy(
    policy: list[dict[str, Any]], service: str, task_name: str
) -> bool:
    """
    Return True when a NorFab service task is allowed by FastMCP tools policy.

    Policy entries are evaluated in order; the first matching rule wins and the
    default action is allow.
    """
    action = "allow"
    for rule in policy:
        if fnmatch(service, rule.get("service", "*")):
            if any(fnmatch(task_name, p) for p in rule.get("tasks", ["*"])):
                action = rule.get("action", "allow").lower()
                break

    return action != "reject"


def make_task_prompt(
    task: dict[str, Any], prompt_metadata: dict[str, Any]
) -> dict[str, Any]:
    """
    Build MCP prompt data from Task-validated metadata.
    """
    prompt_arguments = [
        types.PromptArgument(**argument) for argument in prompt_metadata["arguments"]
    ]
    argument_fields = {
        argument["name"]: (
            StrictStr,
            ... if argument["required"] else "",
        )
        for argument in prompt_metadata["arguments"]
    }
    arguments_model = create_model(
        f"{task['service']}_{task['name']}_{prompt_metadata['name']}_arguments",
        __config__=ConfigDict(extra="forbid"),
        **argument_fields,
    )
    published_name = (
        f"service_{task['service']}__task_{task['name']}"
        f"__prompt_{prompt_metadata['name']}"
    )
    return {
        "prompt": types.Prompt(
            name=published_name,
            title=prompt_metadata["title"],
            description=prompt_metadata["description"],
            arguments=prompt_arguments,
        ),
        "metadata": prompt_metadata,
        "arguments_model": arguments_model,
        "task": task,
    }


def make_task_guardrails(
    worker: Any, task: dict[str, Any], tool_metadata: dict[str, Any]
) -> list[dict[str, Any]]:
    """
    Build effective FastMCP guardrails from task metadata and inventory.
    """
    tools_inventory = worker.fastmcp_inventory.get("tools", {})
    guardrails_metadata = []
    task_guardrails = tool_metadata.pop("guardrails", [])

    if not tools_inventory.get("disable_builtin_guardrails", False):
        guardrails_metadata.extend(
            TaskMCPGuardrail.model_validate(guardrail).model_dump()
            for guardrail in task_guardrails
        )

    inventory_guardrails = tools_inventory.get("guardrails", [])
    if inventory_guardrails:
        if not isinstance(inventory_guardrails, list):
            raise ValueError("FastMCP tools.guardrails must be a list")
        for guardrail in inventory_guardrails:
            if guardrail.get("service") != task["service"]:
                continue
            if guardrail.get("task") != task["name"]:
                continue
            inventory_guardrail = dict(guardrail)
            inventory_guardrail.pop("service")
            inventory_guardrail.pop("task")
            guardrails_metadata.append(
                TaskMCPGuardrail.model_validate(inventory_guardrail).model_dump()
            )

    return guardrails_metadata


def make_task_result_guardrails(
    worker: Any, task: dict[str, Any], tool_metadata: dict[str, Any]
) -> list[dict[str, Any]]:
    """Build effective task and inventory result guardrails in authored order."""
    tools_inventory = worker.fastmcp_inventory.get("tools", {})
    result_guardrails_metadata = []
    task_result_guardrails = tool_metadata.pop("result_guardrails", None) or []

    if not tools_inventory.get("disable_builtin_guardrails", False):
        for guardrail in task_result_guardrails:
            TaskMCPResultGuardrail.model_validate(guardrail)
            result_guardrails_metadata.append(guardrail)

    inventory_result_guardrails = tools_inventory.get("result_guardrails") or []

    for guardrail in inventory_result_guardrails:
        inventory_guardrail = copy.deepcopy(guardrail)
        service_selector = inventory_guardrail.pop("service")
        task_selector = inventory_guardrail.pop("task")
        TaskMCPResultGuardrail.model_validate(inventory_guardrail)

        if fnmatch(task["service"], service_selector) and fnmatch(
            task["name"], task_selector
        ):
            result_guardrails_metadata.append(inventory_guardrail)

    return result_guardrails_metadata


def iter_result_string_leaves(
    container: dict | list,
    key: Any,
    path: str,
) -> Iterator[tuple[dict | list, Any, str, str]]:
    """Yield mutable containers for string leaves below a result field."""
    value = container[key]
    if isinstance(value, dict):
        for child_key in value:
            yield from iter_result_string_leaves(
                value, child_key, f"{path}.{child_key}"
            )
    elif isinstance(value, list):
        for index in range(len(value)):
            yield from iter_result_string_leaves(value, index, f"{path}[{index}]")
    elif isinstance(value, str):
        yield container, key, path, value


def apply_task_result_guardrails(
    tool_name: str,
    service: str,
    task_name: str,
    raw_result: dict[str, Any] | None,
    result_guardrails: list[dict[str, Any]],
    worker_name: str,
    disable_builtin_guardrails: bool = False,
) -> dict[str, Any] | None:
    """Apply ordered rules and enabled defaults to one deep MCP delivery copy."""
    if raw_result is None:
        return None

    delivery_result = copy.deepcopy(raw_result)
    if not disable_builtin_guardrails:
        # let a configured character limit replace the default
        has_character_limit = any(
            rule["type"] == "characters_limit" for rule in result_guardrails
        )
        result_guardrails = result_guardrails + [
            rule
            for rule in BUILTIN_RESULT_GUARDRAILS
            if not has_character_limit or rule["type"] != "characters_limit"
        ]

    for guardrail in result_guardrails:
        guardrail_type = guardrail["type"]

        if guardrail_type == "limit":
            serialized_size = len(orjson.dumps(delivery_result))
            limit = guardrail["limit"]
            if serialized_size <= limit:
                continue

            message = guardrail.get("message") or (
                f"Guardrail omitted the result for tool '{tool_name}' because its "
                f"size of {serialized_size} bytes exceeded the limit of {limit} bytes."
            )
            message = f"{worker_name}: {message}"
            log.warning(message)
            return {
                responding_worker: Result(
                    result=message,
                    failed=False,
                    juuid=worker_result.get("juuid"),
                    task=worker_result.get("task"),
                    service=worker_result.get("service"),
                ).model_dump()
                for responding_worker, worker_result in delivery_result.items()
            }

        elif guardrail_type == "characters_limit":
            serialized_size = len(str(delivery_result))
            limit = guardrail["limit"]
            if serialized_size <= limit:
                continue

            message = guardrail.get("message") or (
                f"result omitted for tool '{tool_name}' because its size of "
                f"{serialized_size} characters exceeded the limit of {limit} characters."
            )
            message = f"{worker_name}: {message}"
            log.warning(message)
            return {
                responding_worker: Result(
                    result={},
                    errors=[message],
                    failed=False,
                    juuid=worker_result.get("juuid"),
                    task=worker_result.get("task"),
                    service=worker_result.get("service"),
                ).model_dump()
                for responding_worker, worker_result in delivery_result.items()
            }

        elif guardrail_type == "replace":
            match_values = guardrail["match"]
            if isinstance(match_values, str):
                match_values = [match_values]
            patterns = [re.compile(value) for value in match_values]
            replacement_count = 0

            for worker_result in delivery_result.values():
                for field in ("result", "diff"):
                    for container, key, _, value in iter_result_string_leaves(
                        worker_result, field, field
                    ):
                        for pattern in patterns:
                            value, count = pattern.subn(guardrail["replace"], value)
                            replacement_count += count
                        container[key] = value

            if replacement_count:
                log.warning(
                    f"Guardrail replaced {replacement_count} matches in the result "
                    f"for tool '{tool_name}'"
                )

        elif guardrail_type == "regex":
            match_values = guardrail["match"]
            if isinstance(match_values, str):
                match_values = [match_values]
            patterns = [re.compile(value) for value in match_values]
            blocked_fields = 0

            for worker_name, worker_result in delivery_result.items():
                for field in ("result", "diff"):
                    matched_path = None
                    for _, _, path, value in iter_result_string_leaves(
                        worker_result, field, field
                    ):
                        if any(pattern.search(value) for pattern in patterns):
                            matched_path = path
                            break
                    if matched_path is None:
                        continue
                    msg = f"Guardrail withheld content for '{matched_path}', blocked by regex."
                    worker_result[field] = guardrail.get("message") or msg
                    log.warning(msg)
                    blocked_fields += 1

            if blocked_fields:
                log.warning(
                    f"Guardrail withheld {blocked_fields} result fields for tool "
                    f"'{tool_name}' from service '{service}' task '{task_name}'."
                )

    return delivery_result


def check_tool_call_guardrails(
    tool_name: str,
    service: str,
    task_name: str,
    arguments: dict[str, Any],
    guardrails: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Reject matching rejection rules and return matching approval rules."""
    approvals = []
    for guardrail in guardrails:
        if guardrail["field"] not in arguments:
            continue

        selected_values = []
        stack = [arguments[guardrail["field"]]]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif item is not None:
                selected_values.append(str(item))

        match_values = guardrail["match"]
        if isinstance(match_values, str):
            match_values = [match_values]

        matched = False
        for selected_value in selected_values:
            for match_value in match_values:
                if guardrail["type"] == "regex":
                    matched = re.search(match_value, selected_value) is not None
                elif guardrail["type"] == "equals":
                    matched = selected_value.lower() == match_value.lower()
                elif guardrail["type"] == "contains":
                    matched = match_value.lower() in selected_value.lower()

                if matched:
                    break
            if matched:
                break

        if matched:
            action = guardrail.get("action", "reject")
            if action == "reject":
                message = (
                    guardrail.get("message") or "MCP guardrail rejected the tool call"
                )
                log.warning(
                    f"Rejected MCP tool call '{tool_name}' by guardrail: "
                    f"service='{service}', task='{task_name}', "
                    f"field='{guardrail['field']}', type='{guardrail['type']}'"
                )
                raise McpError(
                    types.ErrorData(
                        code=types.INVALID_PARAMS,
                        message=(
                            f"MCP tool call '{tool_name}' rejected by guardrail: "
                            f"{message}"
                        ),
                    )
                )
            elif action == "request_approval":
                approvals.append(guardrail)

    return approvals


def service_tasks_discovery(
    worker: Any, cycles: int = 5, discover_service: str = "all"
) -> dict:
    """
    Discovers available tasks from NorFab services and registers them
    as tools and prompts for the worker. This function periodically queries the
    broker for available services and their tasks, and registers each
    discovered task as a tool in the worker's `norfab_services_tasks`
    dictionary. It continues this process for a specified number of
    cycles or until the worker's exit event is set.

    Args:
        worker: The worker instance responsible for managing service
            tasks and tools.
        cycles (int, optional): The number of discovery cycles to perform.
        discover_service (str, optional): The name of a specific service
            to discover tasks from. If set to "all", tasks from all services
            are discovered. Defaults to "all".
    """
    result = {}
    prompts_result = {}
    while not worker.exit_event.is_set() and cycles > 0:
        tasks = []
        services = []
        try:
            # get a list of workers and construct a list of services
            services = worker.client.mmi("mmi.service.broker", "show_workers")
            services = [
                s["service"]
                for s in services["results"]
                if discover_service == "all" or s["service"] == discover_service
            ]

            # retrieve NorFab services and their tasks
            for service in services:
                # skip already discovered services
                if service in result:
                    continue
                service_tasks = worker.client.run_job(
                    service=service,
                    task="list_tasks",
                    workers="any",
                    timeout=3,
                )
                # skip if client request timed out
                if service_tasks is None:
                    continue
                for wres in service_tasks.values():
                    for t in wres["result"]:
                        t["service"] = service
                    tasks.extend(wres["result"])

            # create tools and prompts for discovered tasks
            policy = worker.fastmcp_inventory.get("tools", {}).get("policy", [])
            for task in tasks:
                # skip MCP capability creation if set to false
                if task["mcp"] is False:
                    continue
                # evaluate policy entries; first match wins, default is allow
                if policy and not is_task_allowed_by_policy(
                    policy, task["service"], task["name"]
                ):
                    continue
                tool_metadata = dict(task["mcp"])
                prompts_metadata = tool_metadata.pop("prompts", [])
                guardrails_metadata = make_task_guardrails(worker, task, tool_metadata)
                result_guardrails_metadata = make_task_result_guardrails(
                    worker, task, tool_metadata
                )

                result.setdefault(task["service"], {})
                prompts_result.setdefault(task["service"], {})
                task_tool = {
                    "name": task["name"],
                    "description": task["description"],
                    "inputSchema": task["inputSchema"],
                    "outputSchema": task["outputSchema"],
                    **tool_metadata,
                }
                task_tool["name"] = (
                    f"service_{task['service']}__task_{task_tool['name']}"
                )
                if task_tool["name"] not in result[task["service"]]:
                    try:
                        result[task["service"]][task_tool["name"]] = {
                            "tool": types.Tool(**task_tool),
                            "task": task,
                            "guardrails": guardrails_metadata,
                            "result_guardrails": result_guardrails_metadata,
                        }
                    except Exception as exc:
                        log.error(
                            f"Failed to discover MCP tool '{task_tool['name']}', "
                            f"error: {exc}"
                        )

                for prompt_metadata in prompts_metadata:
                    prompt_data = make_task_prompt(task, prompt_metadata)
                    published_name = prompt_data["prompt"].name
                    existing_prompt = prompts_result[task["service"]].get(
                        published_name
                    )
                    if existing_prompt is None:
                        prompts_result[task["service"]][published_name] = prompt_data
                    elif existing_prompt["metadata"] != prompt_data["metadata"]:
                        log.warning(
                            f"Prompt '{published_name}' metadata differs "
                            "between workers, keeping the first definition"
                        )

            # save tools and prompts to worker dictionaries
            worker.norfab_services_tasks.update(result)
            worker.norfab_services_prompts.update(prompts_result)
        except Exception as e:
            log.exception(f"Failed to discover services tasks, error: {e}")

        cycles -= 1
        time.sleep(5)

    return result


class FastMCPWorker(NFPWorker):

    def __init__(
        self,
        inventory: str,
        broker: str,
        worker_name: str,
        exit_event: Optional[threading.Event] = None,
        init_done_event: Optional[threading.Event] = None,
        log_level: Optional[str] = None,
    ) -> None:
        super().__init__(inventory, broker, SERVICE, worker_name, exit_event, log_level)
        self.init_done_event = init_done_event
        self.exit_event = exit_event
        self.norfab_services_tasks = {}
        self.norfab_services_prompts = {}
        self.mcp_server_name = "NorFab MCP Server"

        # get inventory from broker
        self.fastmcp_inventory = self.load_inventory()
        self.fastmcp_inventory.setdefault("host", "0.0.0.0")
        self.fastmcp_inventory.setdefault("port", 8001)
        self.fastmcp_inventory.setdefault("authentication_enabled", False)
        self.fastmcp_inventory.setdefault("auth_bearer", {})
        self.authentication_enabled = self.is_authentication_enabled()

        # instantiate cache
        self.cache_dir = os.path.join(self.base_dir, "cache")
        os.makedirs(self.cache_dir, exist_ok=True)
        self.cache = self.get_diskcache()
        self.cache.expire()

        # start FastMCP server
        self.fastmcp_start()

        self.service_tasks_discovery_thread = threading.Thread(
            target=service_tasks_discovery, args=(self,)
        )
        self.service_tasks_discovery_thread.start()

        self.init_done_event.set()

    def get_diskcache(self) -> FanoutCache:
        """
        Initializes and returns a FanoutCache object.

        The FanoutCache is configured with the following parameters:

        - directory: The directory where the cache will be stored.
        - shards: Number of shards to use for the cache.
        - timeout: Timeout for cache operations in seconds.
        - size_limit: Maximum size of the cache in bytes.

        Returns:
            FanoutCache: An instance of FanoutCache configured with the specified parameters.
        """
        return FanoutCache(
            directory=self.cache_dir,
            shards=4,
            timeout=1,  # 1 second
            size_limit=1073741824,  #  1 GigaByte
            disk=SafeDisk.with_options(on_error="miss"),
        )

    def worker_exit(self) -> None:
        os.kill(os.getpid(), signal.SIGTERM)

    def is_authentication_enabled(self) -> bool:
        """
        Return True when MCP bearer token authentication is enabled in inventory.
        """
        value = self.fastmcp_inventory.get("authentication_enabled", False)
        if isinstance(value, str):
            return value.lower() in ("1", "true", "yes", "on")
        return value is True

    def get_auth_server_url(self) -> str:
        """
        Return the default public MCP auth/resource URL.
        """
        host = self.fastmcp_inventory["host"]
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        elif ":" in host and not host.startswith("["):
            host = f"[{host}]"

        return f"http://{host}:{self.fastmcp_inventory['port']}"

    def get_auth_settings(self) -> AuthSettings:
        """
        Build MCP authentication settings from FastMCP inventory.
        """
        auth_bearer = self.fastmcp_inventory.get("auth_bearer", {})
        auth_server_url = self.get_auth_server_url()

        return AuthSettings(
            issuer_url=AnyHttpUrl(auth_bearer.get("issuer_url", auth_server_url)),
            resource_server_url=AnyHttpUrl(
                auth_bearer.get("resource_server_url", auth_server_url)
            ),
            required_scopes=auth_bearer.get("required_scopes"),
        )

    def get_token_scopes(self) -> list[str]:
        """
        Return scopes assigned to locally verified bearer tokens.
        """
        auth_bearer = self.fastmcp_inventory.get("auth_bearer", {})
        return auth_bearer.get("token_scopes", auth_bearer.get("required_scopes", []))

    @Task(
        input=GetVersionInput,
        output=GetVersionResult,
        fastapi={"methods": ["GET"]},
        mcp={
            "annotations": {
                "title": "Get Version",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            }
        },
    )
    def get_version(self) -> Result:
        """
        Retrieves version information for key libraries and the current Python environment.

        Returns:
            Result: An object containing a dictionary with the version numbers of
                'norfab', 'mcp', 'uvicorn', 'pydantic', the Python version, and the platform.
                If a package is not found, its version will be an empty string.
        """

        libs = {
            "norfab": "",
            "uvicorn": "",
            "pydantic": "",
            "mcp": "",
            "python": sys.version.split(" ")[0],
            "platform": sys.platform,
        }
        # get version of packages installed
        for pkg in libs.keys():
            try:
                libs[pkg] = importlib.metadata.version(pkg)
            except importlib.metadata.PackageNotFoundError:
                pass

        return Result(task=f"{self.name}:get_version", result=libs)

    @Task(
        input=GetInventoryInput,
        output=GetInventoryResult,
        fastapi={"methods": ["GET"]},
        mcp={
            "annotations": {
                "title": "Get Inventory",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            }
        },
    )
    def get_inventory(self) -> Result:
        """
        Retrieves the current inventory from the FastMCP worker.

        Returns:
            Result: An object containing a copy of the worker's inventory and the task name.
        """
        return Result(
            result={**self.fastmcp_inventory},
            task=f"{self.name}:get_inventory",
        )

    @Task(
        input=GetToolsInput,
        output=GetToolsResult,
        fastapi={"methods": ["GET"]},
        mcp={
            "annotations": {
                "title": "Get MCP Tools",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            }
        },
    )
    def get_tools(
        self, brief: bool = False, service: str = "all", name: str = "*"
    ) -> Result:
        """
        Retrieve tools from the available norfab services, optionally filtered by service
        name and tool name pattern.

        Args:
            brief (bool, optional): If True, returns a list of tool names. If False,
                returns a dictionary with tool details.
            service (str, optional): The name of the service to filter tools by.
                Use "all" to include all services.
            name (str, optional): A glob pattern to match tool names.

        Returns:
            Result: An object containing the filtered tools. If brief is True, result
                is a list of tool names. Otherwise, result is a dictionary mapping tool
                names to their details.
        """
        ret = Result(
            result={},
            task=f"{self.name}:get_tools",
        )
        if brief:
            ret.result = []
            for service_name, tasks in self.norfab_services_tasks.items():
                if service == "all" or service_name == service:
                    for tool_name, tool_data in tasks.items():
                        if fnmatch(tool_name, name):
                            ret.result.append(tool_name)
        else:
            for service_name, tasks in self.norfab_services_tasks.items():
                if service == "all" or service_name == service:
                    for tool_name, tool_data in tasks.items():
                        if fnmatch(tool_name, name):
                            tool_definition = tool_data["tool"].model_dump()
                            guardrails = tool_data.get("guardrails")
                            if guardrails:
                                tool_definition["guardrails"] = guardrails
                            result_guardrails = tool_data.get("result_guardrails")
                            if result_guardrails:
                                tool_definition["result_guardrails"] = result_guardrails
                            ret.result[tool_name] = tool_definition

        return ret

    @Task(
        input=GetPromptsInput,
        output=GetPromptsResult,
        fastapi={"methods": ["GET"]},
        mcp={
            "annotations": {
                "title": "Get MCP Prompts",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            }
        },
    )
    def get_prompts(
        self, brief: bool = False, service: str = "all", name: str = "*"
    ) -> Result:
        """
        Retrieve prompts published by NorFab services.
        """
        ret = Result(result={} if not brief else [], task=f"{self.name}:get_prompts")
        for service_name, prompts in self.norfab_services_prompts.items():
            if service != "all" and service_name != service:
                continue
            for prompt_name, prompt_data in prompts.items():
                if not fnmatch(prompt_name, name):
                    continue
                if brief:
                    ret.result.append(prompt_name)
                else:
                    prompt_definition = prompt_data["prompt"].model_dump()
                    prompt_definition["messages"] = prompt_data["metadata"]["messages"]
                    ret.result[prompt_name] = prompt_definition

        return ret

    @Task(input=BearerTokenStoreInput, output=BoolResult, fastapi=False, mcp=False)
    def bearer_token_store(
        self, job: Job, username: str, token: str, expire: int = None
    ) -> Result:
        """
        Store a bearer token in the FastMCP worker token database.
        """
        expire = expire or self.fastmcp_inventory.get("auth_bearer", {}).get(
            "token_ttl", expire
        )
        self.cache.expire()
        cache_key = f"bearer_token::{token}"
        if cache_key in self.cache:
            user_token = self.cache.get(cache_key)
        else:
            user_token = {
                "token": token,
                "username": username,
                "created": str(datetime.now()),
            }
        self.cache.set(cache_key, user_token, expire=expire, tag=username)

        return Result(task=f"{self.name}:bearer_token_store", result=True)

    @Task(input=BearerTokenDeleteInput, output=BoolResult, fastapi=False, mcp=False)
    def bearer_token_delete(
        self, job: Job, username: str = None, token: str = None
    ) -> Result:
        """
        Delete bearer tokens by username or token value.
        """
        self.cache.expire()
        token_removed_count = 0
        if token:
            cache_key = f"bearer_token::{token}"
            if cache_key in self.cache:
                if self.cache.delete(cache_key, retry=True):
                    token_removed_count = 1
                else:
                    raise RuntimeError(f"Failed to remove {username} token from cache")
        elif username:
            token_removed_count = self.cache.evict(tag=username, retry=True)
        else:
            raise Exception("Cannot delete, either username or token must be provided")

        log.info(
            f"{self.name} removed {token_removed_count} token(s) for user {username}"
        )

        return Result(task=f"{self.name}:bearer_token_delete", result=True)

    @Task(
        input=BearerTokenListInput,
        output=BearerTokenListResult,
        fastapi=False,
        mcp=False,
    )
    def bearer_token_list(self, job: Job, username: str = None) -> Result:
        """
        List bearer tokens stored in the FastMCP worker token database.
        """
        self.cache.expire()
        ret = Result(task=f"{self.name}:bearer_token_list", result=[])

        for cache_key in self.cache:
            if not str(cache_key).startswith("bearer_token::"):
                continue
            token_data, expires, tag = self.cache.get(
                cache_key, expire_time=True, tag=True
            )
            if username and tag != username:
                continue
            if expires is not None:
                expires = datetime.fromtimestamp(expires)
            creation = datetime.fromisoformat(token_data["created"])
            age = datetime.now() - creation
            ret.result.append(
                {
                    "username": token_data["username"],
                    "token": token_data["token"],
                    "age": str(age),
                    "creation": str(creation),
                    "expires": str(expires),
                }
            )

        if not ret.result:
            ret.result = [
                {
                    "username": "",
                    "token": "",
                    "age": "",
                    "creation": "",
                    "expires": "",
                }
            ]

        return ret

    @Task(input=BearerTokenCheckInput, output=BoolResult, fastapi=False, mcp=False)
    def bearer_token_check(self, token: str, job: Job) -> Result:
        """
        Check if a bearer token is present and active in the FastMCP token database.
        """
        self.cache.expire()
        cache_key = f"bearer_token::{token}"
        return Result(
            task=f"{self.name}:bearer_token_check", result=cache_key in self.cache
        )

    @Task(
        input=DiscoverInput,
        output=DiscoverResult,
        fastapi={"methods": ["POST"]},
        mcp={
            "annotations": {
                "title": "Discover MCP Tools",
                "readOnlyHint": False,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            }
        },
    )
    def discover(self, job, service: str = "all", progress: bool = True) -> Result:
        """
        Discovers available service tasks and generates MCP tools and prompts.

        Args:
            service (str, optional): The name of the service to discover. Defaults to "all".

        Returns:
            Result: An object containing the discovery results for the specified service.
        """
        job.event("discovering NorFab services tasks")
        ret = Result(task=f"{self.name}:discover")
        ret.result = service_tasks_discovery(self, cycles=1, discover_service=service)

        return ret

    @Task(
        input=GetStatusInput,
        output=GetStatusResult,
        fastapi={"methods": ["GET"]},
        mcp={
            "annotations": {
                "title": "Get MCP Status",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            }
        },
    )
    def get_status(self) -> Result:
        """
        Retrieves the current status of the application, including its name,
        URL, and the counts of available tools and prompts.

        Returns:
            Result: An object containing a dictionary with the application's name,
                URL, tool and prompt counts, and the task identifier.
        """
        tools = self.get_tools(brief=True).result
        prompts = self.get_prompts(brief=True).result

        return Result(
            result={
                "name": self.app.name,
                "url": f"http://{self.fastmcp_inventory['host']}:{self.fastmcp_inventory['port']}/mcp/",
                "tools_count": len(tools),
                "prompts_count": len(prompts),
            },
            task=f"{self.name}:get_status",
        )

    def get_allowed_task_call(self, name: str) -> tuple[str, str]:
        """
        Resolve an MCP tool name to a NorFab service/task pair and enforce policy.
        """
        try:
            service_part, tool_part = name.split("__", 1)
        except ValueError as exc:
            raise ValueError(f"Invalid NorFab MCP tool name '{name}'") from exc

        if not service_part.startswith("service_") or not tool_part.startswith("task_"):
            raise ValueError(f"Invalid NorFab MCP tool name '{name}'")

        service = service_part[8:]
        tool_name = tool_part[5:]
        if not service or not tool_name:
            raise ValueError(f"Invalid NorFab MCP tool name '{name}'")

        if service not in self.norfab_services_tasks:
            raise ValueError(f"NorFab service '{service}' not found for tool '{name}'")

        if name not in self.norfab_services_tasks[service]:
            raise ValueError(f"NorFab MCP tool '{name}' is not registered")

        task_name = self.norfab_services_tasks[service][name]["task"]["name"]
        policy = self.fastmcp_inventory.get("tools", {}).get("policy", [])
        if policy and not is_task_allowed_by_policy(policy, service, task_name):
            log.warning(
                f"Rejected MCP tool call '{name}' by policy: "
                f"service='{service}', task='{task_name}'"
            )
            raise PermissionError(
                f"MCP tool call '{name}' is rejected by FastMCP tools policy"
            )

        return service, task_name

    def get_prompt_data(self, name: str) -> dict:
        """
        Resolve a published MCP prompt name to its registry data.
        """
        for prompts in self.norfab_services_prompts.values():
            if name in prompts:
                return prompts[name]
        raise McpError(
            types.ErrorData(
                code=types.INVALID_PARAMS,
                message=f"NorFab MCP prompt '{name}' is not registered",
            )
        )

    def render_task_prompt(
        self,
        prompt_data: dict[str, Any],
        arguments: dict[str, str] | None,
    ) -> types.GetPromptResult:
        """
        Validate client arguments and render a task prompt.
        """
        prompt = prompt_data["prompt"]
        try:
            context = (
                prompt_data["arguments_model"]
                .model_validate(arguments or {})
                .model_dump()
            )
        except ValidationError as exc:
            errors = "; ".join(
                f"{'.'.join(str(item) for item in error['loc'])}: " f"{error['msg']}"
                for error in exc.errors(include_input=False)
            )
            raise McpError(
                types.ErrorData(
                    code=types.INVALID_PARAMS,
                    message=f"Invalid arguments for prompt '{prompt.name}': {errors}",
                )
            ) from exc

        messages = [
            types.PromptMessage(
                role=message["role"],
                content=types.TextContent(
                    type="text",
                    text=self.jinja2_render_templates(
                        [message["content"]["text"]],
                        context=context,
                    ),
                ),
            )
            for message in prompt_data["metadata"]["messages"]
        ]
        return types.GetPromptResult(
            description=prompt.description,
            messages=messages,
        )

    def fastmcp_start(self) -> None:
        """
        Starts the FastMCP server for the NorFab MCP application.

        This method initializes a FastMCP application instance with
        the specified host and port from `self.fastmcp_inventory`.

        It registers four MCP server endpoints:

          - `list_tools`: Asynchronously returns a list of available
            tools by aggregating all tools from `self.norfab_services_tasks`.
          - `call_tool`: Asynchronously handles tool invocation requests by
            parsing the tool name, checking it against ``tools.policy``,
            evaluating registered guardrails, extracting the corresponding
            service and task, and running the job using `self.client.run_job`.
          - `list_prompts`: Returns prompts discovered from task MCP metadata.
          - `get_prompt`: Validates prompt arguments and renders prompt messages
            without dispatching a NorFab job.

        The FastMCP server is started in a separate thread using the
        "streamable-http" transport.
        """
        fastmcp_kwargs = {
            "port": self.fastmcp_inventory["port"],
            "host": self.fastmcp_inventory["host"],
        }
        if self.authentication_enabled:
            fastmcp_kwargs.update(
                {
                    "auth": self.get_auth_settings(),
                    "token_verifier": DiskcacheBearerTokenVerifier(
                        self.cache, scopes=self.get_token_scopes()
                    ),
                }
            )

        self.app = FastMCP(self.mcp_server_name, **fastmcp_kwargs)

        @self.app._mcp_server.list_tools()
        async def list_tools() -> list[types.Tool]:
            ret = []
            for service, tasks in self.norfab_services_tasks.items():
                for tool_name, tool_data in tasks.items():
                    ret.append(tool_data["tool"])  # types.Tool object
            return ret

        @self.app._mcp_server.call_tool()
        async def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
            arguments = arguments or {}
            log.info(f"Calling tool '{name}' with arguments: '{arguments}'")

            service, task_name = self.get_allowed_task_call(name)
            tool_data = self.norfab_services_tasks[service][name]
            try:
                approvals = check_tool_call_guardrails(
                    name,
                    service,
                    task_name,
                    arguments,
                    tool_data.get("guardrails", []),
                )
            except McpError as exc:
                # A rejected call has no service job; report from the local worker.
                return {
                    self.name: Result(
                        result={},
                        errors=[exc.error.message],
                        failed=False,
                        task=task_name,
                        service=SERVICE,
                    ).model_dump()
                }

            if approvals:
                try:
                    ctx = self.app.get_context()
                    for guardrail in approvals:
                        # Only identify the operation; task arguments may contain secrets.
                        response = await asyncio.wait_for(
                            ctx.elicit(
                                message=(
                                    f"service: {service}\ntask: {task_name}\n"
                                    f"{guardrail.get('message') or 'Approve this task?'}"
                                ),
                                schema=TaskMCPApproval,
                            ),
                            timeout=120,
                        )
                        if (
                            response.action != "accept"
                            or response.data.approve is not True
                        ):
                            raise ValueError("approval was not granted")
                except Exception as exc:
                    message = f"task approval failed: {exc or type(exc).__name__}"
                    log.error(message)
                    # No service job exists yet, so report under this MCP worker.
                    return {
                        self.name: Result(
                            result={},
                            errors=[message],
                            failed=False,
                            task=task_name,
                            service=SERVICE,
                        ).model_dump()
                    }

            log.info(
                f"Calling NorFab service '{service}' task '{task_name}' with arguments: '{arguments}'"
            )

            try:
                raw_result = await asyncio.to_thread(
                    self.client.run_job,
                    service=service,
                    task=task_name,
                    kwargs=arguments,
                    workers="all",
                )
                if raw_result is None:
                    raise RuntimeError("NorFab client returned no result")
            except Exception as exc:
                message = f"tool execution failed: {exc}"
                log.error(message)
                return {
                    self.name: Result(
                        result={},
                        errors=[message],
                        failed=True,
                        task=task_name,
                        service=SERVICE,
                    ).model_dump()
                }
            return apply_task_result_guardrails(
                name,
                service,
                task_name,
                raw_result,
                tool_data.get("result_guardrails", []),
                worker_name=self.name,
                disable_builtin_guardrails=self.fastmcp_inventory.get("tools", {}).get(
                    "disable_builtin_guardrails", False
                ),
            )

        @self.app._mcp_server.list_prompts()
        async def list_prompts() -> list[types.Prompt]:
            ret = []
            for prompts in self.norfab_services_prompts.values():
                for prompt_data in prompts.values():
                    ret.append(prompt_data["prompt"])
            return ret

        @self.app._mcp_server.get_prompt()
        async def get_prompt(
            name: str, arguments: dict[str, str] | None
        ) -> types.GetPromptResult:
            log.info(f"Retrieving MCP prompt '{name}'")
            prompt_data = self.get_prompt_data(name)
            return self.render_task_prompt(prompt_data, arguments)

        # Serve directly so the SDK does not replace NorFab logging handlers.
        config = uvicorn.Config(
            app=self.app.streamable_http_app(),
            host=self.fastmcp_inventory["host"],
            port=self.fastmcp_inventory["port"],
            log_config=None,
        )
        self.app_server_thread = threading.Thread(target=uvicorn.Server(config).run)
        self.app_server_thread.start()

        log.info(
            f"{self.name} - MCP server started, serving FastMCP app at "
            f"http://{self.fastmcp_inventory['host']}:{self.fastmcp_inventory['port']}/mcp/"
        )
