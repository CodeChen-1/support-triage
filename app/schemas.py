from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

Category = Literal["enquiry", "refund", "shipping", "complaint", "spam", "unknown"]
Urgency = Literal["low", "medium", "high"]
Sentiment = Literal["positive", "neutral", "negative"]
TicketStatus = Literal["pending", "triaged", "failed"]


class TicketIngestRequest(BaseModel):
    sender: EmailStr
    subject: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=10, max_length=5000)


class TicketExtraction(BaseModel):
    category: Category
    urgency: Urgency
    sentiment: Sentiment
    order_id: str | None = Field(default=None, max_length=50)
    summary: str = Field(max_length=200)


class TicketResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: TicketStatus
    category: Category | None = None
    urgency: Urgency | None = None
    sentiment: Sentiment | None = None
    order_id: str | None = None
    summary: str | None = None
    suggested_reply: str | None = None
    tools_used: list[str] | None = None
    created_at: datetime