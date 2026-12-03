"""温控覆盖复核接口：覆盖清单、判定、缺段反馈、补日志事项与补证/确认。

路由层只做协议转换，业务判断全部在 CoverageService；
所有写操作的结果都落进只增表，回包中断后凭 request_id 或主键可原样回查。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.schemas import (
    DispatchTaskPayload,
    EvidencePayload,
    FeedbackPayload,
    SignFeedbackPayload,
    TaskActionPayload,
)
from app.services.coverage import coverage_service

router = APIRouter(prefix="/api/coverage", tags=["温控覆盖复核"])


def _unwrap(result: tuple[dict[str, Any] | None, str]) -> dict[str, Any]:
    payload, error = result
    if payload is None:
        raise HTTPException(status_code=400, detail=error)
    return {"ok": True, "message": "操作成功", "data": payload}


@router.get("/checklist")
def checklist() -> dict[str, Any]:
    """样本复核清单：同步每个样本的温控覆盖结果、缺段、反馈与补日志事项。"""
    return {"ok": True, "items": coverage_service.checklist()}


@router.get("/samples/{sample_id}/evaluation")
def evaluate(sample_id: int) -> dict[str, Any]:
    snapshot = coverage_service.evaluate_sample(sample_id)
    if snapshot.get("verdict") == "不可判定" and not snapshot.get("evaluable"):
        raise HTTPException(status_code=400, detail=snapshot.get("reason", "不可判定"))
    return {"ok": True, "data": snapshot}


@router.post("/feedback")
def open_feedback(payload: FeedbackPayload) -> dict[str, Any]:
    """打开缺段反馈并固化快照；相同 request_id 重试返回原反馈（中断恢复）。"""
    return _unwrap(coverage_service.open_feedback(
        payload.sample_id, payload.actor, payload.request_id, payload.note))


@router.post("/feedback/{feedback_id}/sign")
def sign_feedback(feedback_id: str, payload: SignFeedbackPayload) -> dict[str, Any]:
    return _unwrap(coverage_service.sign_feedback(
        feedback_id, payload.actor, payload.note))


@router.get("/feedback/{feedback_id}")
def get_feedback(feedback_id: str) -> dict[str, Any]:
    view = coverage_service.get_feedback(feedback_id)
    if view is None:
        raise HTTPException(status_code=404, detail=f"反馈 {feedback_id} 不存在")
    return {"ok": True, "data": view}


@router.get("/feedback")
def list_feedback(sample_id: int | None = None) -> dict[str, Any]:
    return {"ok": True, "items": coverage_service.list_feedback(sample_id)}


@router.post("/tasks")
def dispatch_task(payload: DispatchTaskPayload) -> dict[str, Any]:
    """派发补日志事项，回执明确口径、待补起点和实际采用的日志。"""
    return _unwrap(coverage_service.dispatch_task(
        payload.sample_id, payload.actor, payload.basis,
        payload.feedback_id, payload.note))


@router.get("/tasks")
def list_tasks(sample_id: int | None = None) -> dict[str, Any]:
    return {"ok": True, "items": coverage_service.list_tasks(sample_id)}


@router.get("/tasks/{task_id}")
def get_task(task_id: str) -> dict[str, Any]:
    view = coverage_service.get_task(task_id)
    if view is None:
        raise HTTPException(status_code=404, detail=f"补日志事项 {task_id} 不存在")
    return {"ok": True, "data": view}


@router.post("/tasks/{task_id}/evidence")
def submit_evidence(task_id: str, payload: EvidencePayload) -> dict[str, Any]:
    """登记补证日志；未实际覆盖所派缺段会被拒绝并指出仍缺时间。"""
    return _unwrap(coverage_service.submit_evidence(
        task_id, payload.log_ids, payload.actor, payload.note))


@router.post("/tasks/{task_id}/confirm")
def confirm_task(task_id: str, payload: TaskActionPayload) -> dict[str, Any]:
    """全部补齐后另办确认。"""
    return _unwrap(coverage_service.confirm_task(
        task_id, payload.actor, payload.note))


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: str, payload: TaskActionPayload) -> dict[str, Any]:
    return _unwrap(coverage_service.cancel_task(
        task_id, payload.actor, payload.note))
