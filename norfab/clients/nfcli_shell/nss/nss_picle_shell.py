from typing import Any

from picle.models import Outputters, PipeFunctionsModel
from pydantic import BaseModel, Field, StrictBool

from norfab.workers.nss_worker.nss_models import SyncFromInput

from ..common import ClientRunJobArgs, log_error_or_result, run_future_job


class SyncFromShell(
    ClientRunJobArgs, SyncFromInput, use_enum_values=True, populate_by_name=True
):
    @staticmethod
    def run(*args: Any, **kwargs: Any) -> Any:
        workers = kwargs.pop("workers", "all")
        timeout = kwargs.pop("timeout", 600)
        verbose_result = kwargs.pop("verbose_result", False)
        nowait = kwargs.pop("nowait", False)
        if isinstance(kwargs.get("devices"), str):
            kwargs["devices"] = [kwargs["devices"]]

        result = run_future_job(
            "nss",
            "sync_from",
            workers=workers,
            args=args,
            kwargs=kwargs,
            timeout=timeout,
            nowait=nowait,
        )
        if nowait:
            return result, Outputters.outputter_nested
        return log_error_or_result(result, verbose_result=verbose_result)

    class PicleConfig:
        outputter = Outputters.outputter_nested
        pipe = PipeFunctionsModel


class StartLadybugExplorer(BaseModel, populate_by_name=True):
    docker: StrictBool = Field(
        True,
        alias="docker=true",
        json_schema_extra={"presence": True},
        description="Launch the installed Docker image",
    )
    npm: StrictBool = Field(
        False,
        alias="docker=false",
        json_schema_extra={"presence": True},
        description="Launch the installed Explorer with npm",
    )

    @staticmethod
    def run(
        workers: str | list[str] = "any", docker: bool = True, npm: bool = False
    ) -> Any:
        result = run_future_job(
            "nss",
            "ladybug_explorer_start",
            workers=workers,
            kwargs={"docker": docker and not npm},
        )
        if result:
            return log_error_or_result(result)

    workers: str | list[str] = Field(None, description="NSS worker to target")


class StopLadybugExplorer(BaseModel):
    workers: str | list[str] = Field(None, description="NSS worker to target")

    @staticmethod
    def run(workers: str | list[str] = "any") -> Any:
        result = run_future_job("nss", "ladybug_explorer_stop", workers=workers)
        if result:
            return log_error_or_result(result)


class NetworkStateCommands(BaseModel):
    sync_from: SyncFromShell = Field(
        None, alias="sync-from", description="Collect device configuration into NSS"
    )
    start_ladybug_explorer: StartLadybugExplorer = Field(
        None,
        alias="start-ladybug-explorer",
        description="Launch Ladybug Explorer on an NSS worker",
    )
    stop_ladybug_explorer: StopLadybugExplorer = Field(
        None,
        alias="stop-ladybug-explorer",
        description="Stop Ladybug Explorer on an NSS worker",
    )

    class PicleConfig:
        subshell = True
        prompt = "nf[network-state]#"
