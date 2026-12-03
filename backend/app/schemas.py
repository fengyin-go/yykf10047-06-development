"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class FeedbackPayload(BaseModel):
    sample_id: int
    actor: str = "复核员"
    request_id: str | None = None
    note: str | None = None


class SignFeedbackPayload(BaseModel):
    actor: str = "复核员"
    note: str | None = None


class DispatchTaskPayload(BaseModel):
    sample_id: int
    actor: str = "值班员"
    basis: str = "current"  # current=按当前实际缺段；feedback=按反馈打开时的缺段快照
    feedback_id: str | None = None
    note: str | None = None


class EvidencePayload(BaseModel):
    log_ids: list[int]
    actor: str = "值班员"
    note: str | None = None


class TaskActionPayload(BaseModel):
    actor: str = "值班员"
    note: str | None = None
