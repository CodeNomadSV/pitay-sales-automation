from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Intent = Literal["wholesale", "product", "order_status", "other"]
Status = Literal["processing", "review", "approved", "rejected", "failed"]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1500)]
DraftText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1200)]


class InputEvent(BaseModel):
    event_id: UUID
    message: Message
    source: Literal["web", "telegram", "n8n"] = "web"


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Intent


class OrderDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    quantity: Annotated[int, Field(gt=0, le=100_000)] | None = None
    package_weight_grams: Annotated[int, Field(gt=0, le=100_000)] | None = None


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reply: DraftText
    details: OrderDetails = Field(default_factory=OrderDetails)


class Record(InputEvent):
    status: Status
    intent: Intent | None = None
    draft: str | None = None
    details: OrderDetails = Field(default_factory=OrderDetails)
    error: Literal["routing_unavailable", "drafting_unavailable"] | None = None
    created_at: str


class Review(BaseModel):
    decision: Literal["approve", "reject"]


class Lead(BaseModel):
    event_id: UUID
    message: str
    approved_reply: str
    details: OrderDetails
