from pydantic import BaseModel, Field, StrictBool, StrictStr

from norfab.models import Result


class SyncFromInput(BaseModel, use_enum_values=True, populate_by_name=True):
    devices: list[StrictStr] | StrictStr = Field(
        ..., min_length=1, description="Nornir device names"
    )


class DeviceSyncResult(BaseModel):
    status: StrictStr = Field(..., description="Device synchronization status")
    errors: list[StrictStr] = Field(default_factory=list, description="Device errors")


class SyncFromResult(Result):
    result: dict[StrictStr, DeviceSyncResult] = Field(
        ..., description="Results by device name"
    )


class LadybugExplorerStartInput(BaseModel, use_enum_values=True, populate_by_name=True):
    docker: StrictBool = Field(True, description="Start Explorer using Docker")


class LadybugExplorerStopInput(BaseModel, use_enum_values=True, populate_by_name=True):
    pass


class LadybugExplorerResult(Result):
    result: StrictStr = Field(..., description="Explorer lifecycle status")
