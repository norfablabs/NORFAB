import builtins
from enum import Enum
from typing import Dict, List, Optional, Union

from picle.models import Outputters
from pydantic import (
    BaseModel,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
)

from ..common import log_error_or_result

# ---------------------------------------------------------------------------------------------
# COMMON FUNCTIONS
# ---------------------------------------------------------------------------------------------


def tabulate_worker_results(
    result: dict,
    table: Union[dict, str, bool],
    headers: Union[str, list] = "keys",
    headers_exclude: Union[str, list] = None,
    sortby: str = "host",
    reverse: bool = False,
):
    """Return tabulated list-of-dicts worker results or raw result if shape differs."""
    if not isinstance(result, dict):
        return result

    table_data = []

    for w_name, w_res in result.items():
        if not isinstance(w_res, list):
            return result

        for item in w_res:
            if not isinstance(item, dict):
                return result

            table_data.append({**item, "worker": w_name})

    table_kwargs = {
        "headers_exclude": headers_exclude or [],
        "sortby": sortby,
        "reverse": reverse,
        "maxcolwidths": 80,
    }

    if table in ["brief", "terse"]:
        table_kwargs.update(
            {
                "tablefmt": "grid" if table == "brief" else "simple",
                "showindex": True,
                "headers": (
                    ["host", "name", "result", "exception"]
                    if headers == "keys"
                    else headers
                ),
            }
        )
    elif table is True:
        table_kwargs.update(
            {"tablefmt": "simple", "showindex": False, "headers": headers}
        )
    elif table == "extend":
        extended_table_data = []
        for row in table_data:
            row_result = row.get("result")
            if isinstance(row_result, list):
                for item in row_result:
                    if isinstance(item, dict):
                        extended_table_data.append({**row, **item})
                    else:
                        extended_table_data.append({**row, "result": item})
            else:
                extended_table_data.append(row)
        table_data = extended_table_data
        table_kwargs.update(
            {"tablefmt": "simple", "showindex": False, "headers": headers}
        )
    elif isinstance(table, dict):
        table_kwargs.update(table)
        table_kwargs.setdefault("headers", headers)
        table_kwargs.setdefault("showindex", False)
    elif table is False:
        return table_data
    else:
        return table_data

    if table_kwargs.get("headers") == "keys":
        table_kwargs["headers"] = None

    return Outputters.outputter_tabulate_table(list(table_data), **table_kwargs)


# ---------------------------------------------------------------------------------------------
# COMMON MODELS
# ---------------------------------------------------------------------------------------------


class NornirCommonArgs(BaseModel):
    add_details: Optional[StrictBool] = Field(
        False,
        description="Add task details to results",
        json_schema_extra={"presence": True},
        alias="add-details",
    )
    run_num_workers: Optional[StrictInt] = Field(
        None,
        description="RetryRunner number of threads for tasks execution",
        alias="num-workers",
    )
    run_num_connectors: Optional[StrictInt] = Field(
        None,
        description="RetryRunner number of threads for device connections",
        alias="num-connectors",
    )
    run_connect_retry: Optional[StrictInt] = Field(
        None,
        description="RetryRunner number of connection attempts",
        alias="connect-retry",
    )
    run_task_retry: Optional[StrictInt] = Field(
        None,
        description="RetryRunner number of attempts to run task",
        alias="task-retry",
    )
    run_reconnect_on_fail: Optional[StrictBool] = Field(
        None,
        description="RetryRunner perform reconnect to host on task failure",
        json_schema_extra={"presence": True},
        alias="reconnect-on-fail",
    )
    run_connect_check: Optional[StrictBool] = Field(
        None,
        description="RetryRunner test TCP connection before opening actual connection",
        json_schema_extra={"presence": True},
        alias="connect-check",
    )
    run_connect_timeout: Optional[StrictInt] = Field(
        None,
        description="RetryRunner timeout in seconds to wait for test TCP connection to establish",
        alias="connect-timeout",
    )
    run_creds_retry: Optional[List] = Field(
        None,
        description="RetryRunner list of connection credentials and parameters to retry",
        alias="creds-retry",
    )
    tf: Optional[StrictStr] = Field(
        None,
        description="File group name to save task results to on worker file system",
    )
    tf_skip_failed: Optional[StrictBool] = Field(
        None,
        description="Save results to file for failed tasks",
        json_schema_extra={"presence": True},
        alias="tf-skip-failed",
    )
    diff: Optional[StrictStr] = Field(
        None,
        description="File group name to run the diff for",
    )
    diff_last: Optional[Union[StrictStr, StrictInt]] = Field(
        None,
        description="File version number to diff, default is 1 (last)",
        alias="diff-last",
    )
    progress: Optional[StrictBool] = Field(
        True,
        description="Display progress events",
        json_schema_extra={"presence": True},
    )


class EnumTableTypes(str, Enum):
    table_brief = "brief"
    table_terse = "terse"
    table_extend = "extend"


class TabulateTableModel(BaseModel):
    table: Union[EnumTableTypes, Dict, StrictBool] = Field(
        None,
        description="Table format (brief, terse, extend) or parameters or True",
        json_schema_extra={"presence": "brief"},
    )
    headers: Union[StrictStr, List[StrictStr]] = Field(
        None, description="Table headers"
    )
    headers_exclude: Union[StrictStr, List[StrictStr]] = Field(
        None, description="Table headers to exclude", alias="headers-exclude"
    )
    sortby: StrictStr = Field(None, description="Table header column to sort by")
    reverse: StrictBool = Field(
        None,
        description="Table reverse the sort by order",
        json_schema_extra={"presence": True},
    )

    def source_table() -> list[str]:
        return ["brief", "terse", "extend", "True"]


class NorniHostsFilters(BaseModel):
    """
    Model to list common filter arguments for FFun function
    """

    FO: Optional[Union[Dict, List[Dict]]] = Field(
        None, title="Filter Object", description="Filter hosts using Filter Object"
    )
    FB: Optional[Union[List[str], str]] = Field(
        None,
        title="Filter gloB",
        description="Filter hosts by name using Glob Patterns",
    )
    FH: Optional[Union[List[StrictStr], StrictStr]] = Field(
        None, title="Filter Hostname", description="Filter hosts by hostname"
    )
    FC: Optional[Union[List[str], str]] = Field(
        None,
        title="Filter Contains",
        description="Filter hosts containment of pattern in name",
    )
    FR: Optional[Union[List[str], str]] = Field(
        None,
        title="Filter Regex",
        description="Filter hosts by name using Regular Expressions",
    )
    FG: Optional[StrictStr] = Field(
        None, title="Filter Group", description="Filter hosts by group"
    )
    FP: Optional[Union[List[StrictStr], StrictStr]] = Field(
        None,
        title="Filter Prefix",
        description="Filter hosts by hostname using IP Prefix",
    )
    FL: Optional[Union[List[StrictStr], StrictStr]] = Field(
        None, title="Filter List", description="Filter hosts by names list"
    )
    FM: Optional[Union[List[StrictStr], StrictStr]] = Field(
        None, title="Filter platforM", description="Filter hosts by platform"
    )
    FX: Optional[Union[List[str], str]] = Field(
        None, title="Filter eXclude", description="Filter hosts excluding them by name"
    )
    FN: Optional[StrictBool] = Field(
        None,
        title="Filter Negate",
        description="Negate the match",
        json_schema_extra={"presence": True},
    )

    @staticmethod
    def source_workers() -> list:
        NFCLIENT = builtins.NFCLIENT
        reply = NFCLIENT.mmi(
            "mmi.service.broker", "show_workers", kwargs={"service": "nornir"}
        )
        reply = reply["results"]
        return ["all", "any"] + [w["name"] for w in reply]

    @staticmethod
    def source_hosts(workers: Union[str, list[str], None] = None) -> list:
        results = builtins.NFCLIENT.run_job(
            "nornir", "get_nornir_hosts", workers=workers or "all"
        )
        return sorted(
            {
                host
                for result in (results or {}).values()
                if not result["failed"]
                for host in (result["result"] or [])
            }
        )

    @staticmethod
    def source_FL(workers: Union[str, list[str], None] = None) -> list:
        return NorniHostsFilters.source_hosts(workers=workers)

    @staticmethod
    def get_nornir_hosts(**kwargs: object):
        workers = kwargs.pop("workers", "all")
        timeout = kwargs.pop("timeout", 600)
        verbose_result = kwargs.pop("verbose_result")

        result = builtins.NFCLIENT.run_job(
            "nornir",
            "get_nornir_hosts",
            workers=workers,
            kwargs=kwargs,
            timeout=timeout,
        )
        result = log_error_or_result(result, verbose_result=verbose_result)

        return result
