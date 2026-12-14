from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field

Status = Literal["initiated", "ringing", "in-progress", "completed", "failed"]

# Position of each status in the call lifecycle. completed and failed are both
# terminal, so they share the top rank.
STATUS_RANK: dict[str, int] = {
    "initiated": 1,
    "ringing": 2,
    "in-progress": 3,
    "completed": 4,
    "failed": 4,
}


class CallEvent(BaseModel):
    event_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)
    status: Status
    timestamp: AwareDatetime  # reject timestamps without a timezone
    metadata: dict[str, Any] = Field(default_factory=dict)


class CallState(BaseModel):
    call_id: str
    status: Status
    status_timestamp: datetime
    last_event_id: str
    metadata: dict[str, Any]
    updated_at: datetime


class EventAck(BaseModel):
    event_id: str
    duplicate: bool
    applied: bool
    call: CallState
