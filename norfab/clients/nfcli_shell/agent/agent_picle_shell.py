import logging
from typing import Any, Optional

from picle.models import Outputters, PipeFunctionsModel
from pydantic import (
    BaseModel,
    Field,
    StrictBool,
    StrictStr,
)
from rich.console import Console

from ..common import ClientRunJobArgs, log_error_or_result, run_future_job

RICHCONSOLE = Console()
SERVICE = "agent"
log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------------------------
# AGENT SERVICE SHELL SHOW COMMANDS MODELS
# ---------------------------------------------------------------------------------------------


class AgentShowCommandsModel(BaseModel):
    inventory: Any = Field(
        None,
        description="show agent inventory data",
        json_schema_extra={"function": "get_inventory"},
    )
    version: Any = Field(
        None,
        description="show agent service version report",
        json_schema_extra={
            "outputter": Outputters.outputter_yaml,
            "absolute_indent": 2,
            "function": "get_version",
        },
    )
    status: Any = Field(
        None,
        description="show agent status",
        json_schema_extra={"function": "get_status"},
    )

    class PicleConfig:
        outputter = Outputters.outputter_nested
        pipe = PipeFunctionsModel

    @staticmethod
    def get_inventory(**kwargs: object):
        workers = kwargs.pop("workers", "all")
        result = run_future_job("agent", "get_inventory", workers=workers)
        result = log_error_or_result(result)
        return result

    @staticmethod
    def get_version(**kwargs: object):
        workers = kwargs.pop("workers", "all")
        result = run_future_job("agent", "get_version", workers=workers)
        result = log_error_or_result(result)
        return result

    @staticmethod
    def get_status(**kwargs: object):
        workers = kwargs.pop("workers", "any")
        result = run_future_job("agent", "get_status", workers=workers, kwargs=kwargs)
        result = log_error_or_result(result)
        return result


# ---------------------------------------------------------------------------------------------
# AGENT RUN TASK SHELL MODEL
# ---------------------------------------------------------------------------------------------


class AgentInvoke(ClientRunJobArgs):
    instructions: StrictStr = Field(None, description="Provide instructions")
    name: StrictStr = Field(
        None,
        description="Override the agent name",
    )
    agent_profile: StrictStr = Field(
        None, alias="agent-profile", description="Agent profile in worker inventory"
    )
    agent_file: StrictStr = Field(
        None, alias="agent-file", description="Published agent definition URL"
    )
    progress: Optional[StrictBool] = Field(
        True,
        description="Emit execution progress",
        json_schema_extra={"presence": True},
    )

    class PicleConfig:
        pipe = PipeFunctionsModel
        outputter = Outputters.outputter_rich_markdown

    @staticmethod
    def source_name(choice: str = None) -> list:
        return ["NorFab"] + ClientRunJobArgs.walk_norfab_files(choice)

    @staticmethod
    def source_agent_file(choice: str = None) -> list:
        # Complete published definition paths through File Sharing.
        return ClientRunJobArgs.walk_norfab_files(choice)

    @staticmethod
    def run(*args: object, **kwargs: object):
        nowait = kwargs.pop("nowait", False)
        workers = kwargs.pop("workers", "any")
        timeout = kwargs.pop("timeout", 600)
        verbose_result = kwargs.get("verbose_result", False)

        # run the job
        result = run_future_job(
            "agent",
            "invoke",
            workers=workers,
            args=args,
            kwargs=kwargs,
            timeout=timeout,
            nowait=nowait,
        )
        if nowait:
            return result, Outputters.outputter_nested

        result = log_error_or_result(result, verbose_result=verbose_result)

        if verbose_result:
            return result, Outputters.outputter_nested
        else:
            return list(result.items())[0][-1]


# ---------------------------------------------------------------------------------------------
# AGENT SERVICE MAIN SHELL MODEL
# ---------------------------------------------------------------------------------------------


class AgentServiceCommands(ClientRunJobArgs):
    invoke: AgentInvoke = Field(
        None,
        description="Invoke an agent to chat or run a task",
    )

    class PicleConfig:
        subshell = True
        prompt = "nf[agent]#"
