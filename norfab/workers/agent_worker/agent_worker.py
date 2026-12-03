import copy
import importlib.metadata
import logging
import os
import sys

import yaml

from norfab.core import agent as core_agent
from norfab.core.agent import AgentProgress, NFAgent
from norfab.core.worker import Job, NFPWorker, Task
from norfab.models import Result

from .agent_models import (
    GetInventoryInput,
    GetInventoryResult,
    GetStatusInput,
    GetStatusResult,
    GetVersionInput,
    GetVersionResult,
    InvokeInput,
    InvokeResult,
)

SERVICE = "agent"

log = logging.getLogger(__name__)


class AgentWorker(NFPWorker):
    """
    This class represents a worker that interacts with a language model to
    handle various tasks such as chatting with users, retrieving inventory,
    and producing version reports of Python packages.

    Args:
        inventory: The inventory object to be used by the worker.
        broker (str): The broker URL to connect to.
        worker_name (str): The name of this worker.
        exit_event: An event that, if set, indicates the worker needs to stop/exit.
        init_done_event: An event to set when the worker has finished initializing.
        log_level (str): The logging level of this worker. Defaults to "WARNING".

    """

    def __init__(
        self,
        inventory: object,
        broker: str,
        worker_name: str,
        exit_event: object = None,
        init_done_event: object = None,
        log_level: str = "WARNING",
    ) -> None:
        super().__init__(inventory, broker, SERVICE, worker_name, exit_event, log_level)
        self.init_done_event = init_done_event

        # get inventory from broker
        self.agent_inventory = self.load_inventory()

        self.init_done_event.set()
        log.info(f"worker {self.name} started")

    def worker_exit(self) -> None:
        pass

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
        Generate a report of the versions of specific Python packages and system information.
        This method collects the version information of several Python packages and system details,
        including the Python version, platform, and a specified language model.

        Returns:
            Result: An object containing a dictionary with the package names as keys and their
                    respective version numbers as values. If a package is not found, its version
                    will be an empty string.
        """
        libs = {
            "norfab": "",
            "langchain": "",
            "langchain-community": "",
            "langchain-core": "",
            "langchain-ollama": "",
            "ollama": "",
            "python": sys.version.split(" ")[0],
            "platform": sys.platform,
        }
        # get version of packages installed
        for pkg in libs.keys():
            try:
                libs[pkg] = importlib.metadata.version(pkg)
            except importlib.metadata.PackageNotFoundError:
                pass

        return Result(result=libs)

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
        NorFab task to retrieve the agent's inventory.

        Returns:
            Result: An instance of the Result class containing the agent's inventory.
        """
        return Result(result=self.agent_inventory)

    @Task(
        input=GetStatusInput,
        output=GetStatusResult,
        fastapi={"methods": ["GET"]},
        mcp={
            "annotations": {
                "title": "Get Status",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            }
        },
    )
    def get_status(self) -> Result:
        """
        NorFab Task that retrieves the status of the agent worker.

        Returns:
            Result: An object containing the status result with a value of "OK".
        """
        return Result(result="OK")

    @Task(
        input=InvokeInput,
        output=InvokeResult,
        fastapi={"methods": ["POST"]},
        mcp={
            "annotations": {
                "title": "Invoke Agent",
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": False,
                "openWorldHint": True,
            }
        },
    )
    def invoke(
        self,
        job: Job,
        instructions: str,
        name: str | None = None,
        verbose_result: bool = False,
        agent_profile: str | None = None,
        agent_file: str | None = None,
    ) -> Result:
        """Run instructions with the built-in agent or a custom definition.

        Args:
            job (Job): Job context used to report execution progress.
            instructions (str): Request sent to the agent.
            name: Override the name from the inventory profile or definition file.
            verbose_result: Return the full invocation payload when true.
            agent_profile: Agent profile in worker inventory. Defaults to the
                built-in NorFab agent when no file is supplied.
            agent_file: Published YAML or Markdown definition URL.

        Returns:
            Result: Final response content or the full invocation payload.
                Each invocation starts a fresh conversation without stored history.
                Failed result if core agent dependencies are missing.

        Raises:
            FileNotFoundError: The custom definition cannot be fetched.
            KeyError: Neither the definition nor inventory supplies an LLM.
            ValueError: The definition is invalid,
                tool names are duplicated, or the provider is unsupported.
            ImportError: A configured provider or optional feature is not installed.
        """
        if not core_agent.HAS_LIBS:
            return Result(failed=True, errors=[core_agent.DEPENDENCY_ERROR])
        if agent_profile is not None and agent_file is not None:
            raise ValueError("select one agent profile or agent file")
        if agent_file is not None:
            source = agent_file.strip()
            selected = None
            content = self.fetch_file(source, raise_on_fail=True, read=True)
            if source.lower().endswith((".md", ".markdown")):
                config = NFAgent.parse_markdown(content, source)
            else:
                config = yaml.safe_load(content)
        else:
            selected = agent_profile if agent_profile is not None else "NorFab"
            source = selected
            if selected == "NorFab":
                config = {}
            else:
                profiles = self.agent_inventory.get("agent_profiles", {})
                if selected not in profiles:
                    raise ValueError(
                        f"agent profile '{selected}' not found in inventory"
                    )
                config = copy.deepcopy(profiles[selected])

        # Use the resolved name to keep each agent's local storage separate.
        profile = name if name is not None else selected
        if profile is None and isinstance(config, dict):
            profile = config.get("name")
        if profile is None:
            raise ValueError(
                f"{source}: agent name is required in the call or definition"
            )
        if isinstance(config, dict):
            if config.get("llm", {}) == {}:
                config["llm"] = self.agent_inventory["default_llm"]
            config["name"] = profile
        job.event(f"getting {profile} agent ready")
        agent = NFAgent(
            self.client,
            config,
            profile=profile,
            source=source,
            rag_storage_dir=os.path.abspath(os.path.join(self.base_dir, "rag")),
        )
        try:
            return Result(
                result=agent.invoke(
                    instructions,
                    verbose_result=verbose_result,
                    callbacks=[AgentProgress(job.event)],
                )
            )
        finally:
            # Release this invocation's resources even if the model or a tool fails.
            agent.close()
