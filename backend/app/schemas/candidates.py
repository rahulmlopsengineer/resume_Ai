from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.entities import ReviewStatus


class CandidateRead(BaseModel):
    id: UUID
    display_name: str | None
    model_config = ConfigDict(from_attributes=True)


class ReviewStatusUpdate(BaseModel):
    review_status: ReviewStatus


class BulkCandidateAction(BaseModel):
    application_ids: list[UUID] = Field(min_length=1, max_length=100)
    action: Literal["status", "mark_reviewed", "note"]
    review_status: ReviewStatus | None = None
    note: str | None = Field(default=None, max_length=10_000)


class RecruiterReviewCreate(BaseModel):
    notes: str = Field(default="", max_length=10_000)


class RecruiterReviewUpdate(BaseModel):
    notes: str = Field(min_length=1, max_length=10_000)


class ReviewHistoryRead(BaseModel):
    event_id: UUID
    action: str
    details: dict
    created_at: str
