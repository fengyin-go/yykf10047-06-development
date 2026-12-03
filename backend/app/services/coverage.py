"""温控覆盖领域服务：覆盖判定、缺段反馈、补日志事项与样本复核清单的编排。

职责边界：
- 覆盖计算口径在 coverage_engine（纯函数），本服务只负责取数、入档和状态流转；
- 反馈与事项的正文在 coverage_store 只增不改，签收/补证/确认都只追加事件；
- 反馈保存“打开时刻”的判定快照，后续补报日志不会改写旧反馈；
- 派事必须写明口径（按反馈/按当前）、待补起点和实际采用的日志。
"""
from __future__ import annotations

from typing import Any

from app.clock import now_text
from app.coverage_store import coverage_store
from app.services.coverage_engine import (
    CRITERIA_VERSION,
    evaluate_coverage,
    format_minutes,
    parse_minutes,
    Interval,
    clip_intervals,
)
from app.store import store

TASK_STATUS_ORDER = ["待补证", "已补证", "已确认", "已撤销"]

# 事项事件类型 -> 落定状态
EVENT_STATUS = {
    "派发": "待补证",
    "补证": "已补证",
    "确认": "已确认",
    "撤销": "已撤销",
}


class CoverageService:
    # ---------------- 取数 ----------------
    @staticmethod
    def _sample(sample_id: int) -> dict[str, Any] | None:
        return store.find("sample", sample_id)

    @staticmethod
    def _logs() -> list[dict[str, Any]]:
        return list(store.rows("temperature"))

    @staticmethod
    def _log(log_id: int) -> dict[str, Any] | None:
        return store.find("temperature", log_id)

    def evaluate_sample(self, sample_id: int) -> dict[str, Any]:
        """按当前最新日志实时计算一次覆盖判定（不入档）。"""
        sample = self._sample(sample_id)
        if sample is None:
            return {"evaluable": False, "reason": f"样本 {sample_id} 不存在",
                    "verdict": "不可判定"}
        snapshot = evaluate_coverage(sample, self._logs())
        snapshot["sample_id"] = sample_id
        snapshot["sample_code"] = sample.get("样本编号")
        return snapshot

    # ---------------- 缺段反馈 ----------------
    def open_feedback(
        self, sample_id: int, actor: str, request_id: str | None = None,
        note: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """打开缺段反馈并固化判定快照；同一 request_id 重试返回原反馈（中断恢复）。"""
        if request_id:
            existing = coverage_store.find_feedback_by_request(request_id.strip())
            if existing is not None:
                return self._feedback_view(existing, reused=True), ""

        sample = self._sample(sample_id)
        if sample is None:
            return None, f"样本 {sample_id} 不存在或已归档"

        snapshot = evaluate_coverage(sample, self._logs())
        if not snapshot["evaluable"]:
            return None, snapshot["reason"]
        snapshot["sample_id"] = sample_id
        snapshot["sample_code"] = sample.get("样本编号")
        # 连同采用日志的完整行快照入档，保证之后补录/撤回仍可回查“当时采用的日志”。
        snapshot["adopted_log_rows"] = [
            dict(self._log(item["log_id"]))
            for item in snapshot["adopted_logs"]
            if self._log(item["log_id"]) is not None
        ]

        feedback_id = coverage_store.next_feedback_id()
        coverage_store.insert_feedback(
            feedback_id, request_id.strip() if request_id else None, sample_id, snapshot,
        )
        coverage_store.add_feedback_event(
            feedback_id, "打开", actor, note,
            {"verdict": snapshot["verdict"],
             "gap_intervals": snapshot["gap_intervals"],
             "criteria_version": snapshot["criteria_version"]},
        )
        record = coverage_store.get_feedback(feedback_id)
        return self._feedback_view(record, reused=False), ""

    def sign_feedback(
        self, feedback_id: str, actor: str, note: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """签收反馈：只追加签收事件，不改正文；每张反馈仅可签收一次。"""
        record = coverage_store.get_feedback(feedback_id)
        if record is None:
            return None, f"反馈 {feedback_id} 不存在"
        if self._feedback_signed(record["id"]):
            return None, f"反馈 {feedback_id} 已签收，不能重复签收或改写"
        coverage_store.add_feedback_event(
            feedback_id, "签收", actor, note,
            {"snapshot_verdict": record["snapshot"]["verdict"],
             "gap_intervals_at_open": record["snapshot"]["gap_intervals"]},
        )
        return self._feedback_view(coverage_store.get_feedback(feedback_id)), ""

    def get_feedback(self, feedback_id: str) -> dict[str, Any] | None:
        record = coverage_store.get_feedback(feedback_id)
        return self._feedback_view(record) if record else None

    def list_feedback(self, sample_id: int | None = None) -> list[dict[str, Any]]:
        return [self._feedback_view(item) for item in
                coverage_store.list_feedback(sample_id)]

    def _feedback_signed(self, feedback_id: str) -> bool:
        return any(
            event["event_type"] == "签收"
            for event in coverage_store.list_feedback_events(feedback_id)
        )

    def _feedback_view(self, record: dict[str, Any], reused: bool | None = None) -> dict[str, Any]:
        events = coverage_store.list_feedback_events(record["id"])
        view = {
            "feedback_id": record["id"],
            "request_id": record["request_id"],
            "sample_id": record["sample_id"],
            "sample_code": record["snapshot"].get("sample_code"),
            "opened_at": record["opened_at"],
            "signed": any(event["event_type"] == "签收" for event in events),
            "signed_at": next(
                (event["created_at"] for event in events
                 if event["event_type"] == "签收"), None),
            "events": events,
            "snapshot": record["snapshot"],
        }
        if reused is not None:
            view["reused_request"] = reused
        return view

    # ---------------- 补日志事项 ----------------
    def dispatch_task(
        self, sample_id: int, actor: str, basis: str = "current",
        feedback_id: str | None = None, note: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """凭回执派发补日志事项。

        basis=feedback：以指定反馈打开时固化的缺段为准（补录前判断，待补从 10:10 起）；
        basis=current ：以当前实际未覆盖时间为准（补录后可能从 10:30 起）。
        无缺段不得派事；回执写明口径、待补起点和实际采用的日志。
        """
        sample = self._sample(sample_id)
        if sample is None:
            return None, f"样本 {sample_id} 不存在或已归档"
        if basis not in ("feedback", "current"):
            return None, "口径 basis 只允许 feedback（按反馈）或 current（按当前实际）"

        if basis == "feedback":
            if not feedback_id:
                return None, "按反馈口径派事必须提供 feedback_id"
            record = coverage_store.get_feedback(feedback_id)
            if record is None or record["sample_id"] != sample_id:
                return None, f"反馈 {feedback_id} 与样本 {sample_id} 不匹配或不存在"
            source = record["snapshot"]
            gaps = source["gap_intervals"]
            adopted = source["adopted_logs"]
        else:
            source = evaluate_coverage(sample, self._logs())
            if not source["evaluable"]:
                return None, source["reason"]
            gaps = source["gap_intervals"]
            adopted = source["adopted_logs"]

        if not gaps:
            return None, "保存区间已被温控日志完整覆盖，没有需要补日志的缺段"

        receipt = {
            "sample_id": sample_id,
            "sample_code": sample.get("样本编号"),
            "basis": basis,
            "basis_label": "按缺段反馈（补录前判断）" if basis == "feedback"
                           else "按当前实际未覆盖时间",
            "feedback_id": feedback_id if basis == "feedback" else None,
            "criteria_version": CRITERIA_VERSION,
            "window": source["window"],
            "dispatched_gaps": gaps,
            "gap_start_hint": gaps[0]["start"],
            "adopted_logs": adopted,
            "note": note,
        }
        task_id = coverage_store.next_task_id()
        coverage_store.insert_task(task_id, feedback_id, sample_id, basis, receipt)
        coverage_store.add_task_event(
            task_id, "派发", actor, note,
            {"dispatched_gaps": gaps, "basis": basis,
             "gap_start_hint": gaps[0]["start"]},
        )
        return self.get_task(task_id), ""

    def submit_evidence(
        self, task_id: str, log_ids: list[int], actor: str, note: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """登记补证日志并核对：所派缺段被实际覆盖才允许完成，否则指出仍缺的时间。"""
        task = coverage_store.get_task(task_id)
        if task is None:
            return None, f"补日志事项 {task_id} 不存在"
        status = self._task_status(task_id)
        if status == "已确认":
            return None, f"事项 {task_id} 已另办确认，不能再补证"
        if status == "已撤销":
            return None, f"事项 {task_id} 已撤销，不能补证"
        if not log_ids:
            return None, "至少要提供一条补报温控日志作为补证"

        evidence_rows: list[dict[str, Any]] = []
        evidence_intervals: list[Interval] = []
        for log_id in log_ids:
            row = self._log(int(log_id))
            if row is None:
                return None, f"温控日志 {log_id} 不存在"
            if row.get("status") == "已撤回":
                return None, f"温控日志 {log_id} 已撤回，不能作为补证"
            start = parse_minutes(row.get("日志开始") or row.get("记录时间"))
            end = parse_minutes(row.get("日志结束"))
            if start is None or end is None or end <= start:
                return None, f"温控日志 {log_id} 的区间无效，不能作为补证"
            evidence_rows.append(dict(row))
            evidence_intervals.append(Interval(start, end))

        uncovered: list[dict[str, Any]] = []
        for gap in task["receipt"]["dispatched_gaps"]:
            window = Interval(parse_minutes(gap["start"]), parse_minutes(gap["end"]))
            covered = clip_intervals(evidence_intervals, window)
            covered_minutes = sum(item.minutes for item in covered)
            if covered_minutes < window.minutes:
                remaining = [
                    {"start": format_minutes(item.start),
                     "end": format_minutes(item.end),
                     "minutes": item.minutes}
                    for item in _subtract(window, covered)
                ]
                uncovered.extend(remaining)

        if uncovered:
            coverage_store.add_task_event(
                task_id, "补证不通过", actor, note,
                {"evidence_log_ids": log_ids, "still_missing": uncovered},
            )
            return None, ("补证未覆盖全部派发缺段，仍缺："
                          + "、".join(f"{x['start']}-{x['end']}" for x in uncovered))

        coverage_store.add_task_event(
            task_id, "补证", actor, note,
            {"evidence_log_ids": log_ids,
             "evidence_logs": evidence_rows,
             "covered_gaps": task["receipt"]["dispatched_gaps"],
             "completed_at": now_text()},
        )
        return self.get_task(task_id), ""

    def confirm_task(
        self, task_id: str, actor: str, note: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """全部补齐后另办确认：只允许从“已补证”进入“已确认”。"""
        task = coverage_store.get_task(task_id)
        if task is None:
            return None, f"补日志事项 {task_id} 不存在"
        status = self._task_status(task_id)
        if status == "已确认":
            return None, f"事项 {task_id} 已确认，不能重复确认"
        if status == "已撤销":
            return None, f"事项 {task_id} 已撤销，不能确认"
        if status != "已补证":
            return None, f"事项 {task_id} 尚处于「{status}」，补证未完成不能确认"
        coverage_store.add_task_event(
            task_id, "确认", actor, note,
            {"confirmed_at": now_text()},
        )
        return self.get_task(task_id), ""

    def cancel_task(
        self, task_id: str, actor: str, note: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        task = coverage_store.get_task(task_id)
        if task is None:
            return None, f"补日志事项 {task_id} 不存在"
        status = self._task_status(task_id)
        if status in ("已确认", "已撤销"):
            return None, f"事项 {task_id} 已{status}，不能撤销"
        coverage_store.add_task_event(task_id, "撤销", actor, note, {})
        return self.get_task(task_id), ""

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        task = coverage_store.get_task(task_id)
        if task is None:
            return None
        events = coverage_store.list_task_events(task_id)
        evidence_log_ids: list[int] = []
        for event in events:
            if event["event_type"] == "补证":
                evidence_log_ids = event["payload"].get("evidence_log_ids", [])
        return {
            "task_id": task["id"],
            "sample_id": task["sample_id"],
            "feedback_id": task["feedback_id"],
            "basis": task["basis"],
            "dispatched_at": task["dispatched_at"],
            "status": self._task_status(task_id),
            "receipt": task["receipt"],
            "evidence_log_ids": evidence_log_ids,
            "events": events,
        }

    def list_tasks(self, sample_id: int | None = None) -> list[dict[str, Any]]:
        return [self.get_task(task["id"])
                for task in coverage_store.list_tasks(sample_id)]

    @staticmethod
    def _task_status(task_id: str) -> str:
        events = coverage_store.list_task_events(task_id)
        for event in reversed(events):
            if event["event_type"] in EVENT_STATUS:
                return EVENT_STATUS[event["event_type"]]
        return "待补证"

    # ---------------- 样本复核清单 ----------------
    def checklist(self) -> list[dict[str, Any]]:
        """温控覆盖结果同步到样本复核清单：缺段显式可辨，存在缺段即不得通过。"""
        items: list[dict[str, Any]] = []
        for sample in store.rows("sample"):
            entry: dict[str, Any] = {
                "sample_id": sample["id"],
                "sample_code": sample.get("样本编号"),
                "sample_status": sample.get("status"),
                "window": None,
                "coverage": None,
                "latest_feedback": None,
                "open_tasks": 0,
                "tasks": [],
            }
            snapshot = evaluate_coverage(sample, self._logs())
            if snapshot["evaluable"]:
                entry["window"] = snapshot["window"]
                entry["coverage"] = {
                    "verdict": snapshot["verdict"],
                    "covered_minutes": snapshot["covered_minutes"],
                    "missing_minutes": snapshot["missing_minutes"],
                    "window_minutes": snapshot["window_minutes"],
                    "gap_intervals": snapshot["gap_intervals"],
                    "covered_intervals": snapshot["covered_intervals"],
                    "criteria_version": snapshot["criteria_version"],
                }
            feedback_list = coverage_store.list_feedback(sample["id"])
            if feedback_list:
                latest = self._feedback_view(feedback_list[-1])
                entry["latest_feedback"] = {
                    "feedback_id": latest["feedback_id"],
                    "opened_at": latest["opened_at"],
                    "signed": latest["signed"],
                    "signed_at": latest["signed_at"],
                    "verdict_at_open": latest["snapshot"]["verdict"],
                    "gaps_at_open": latest["snapshot"]["gap_intervals"],
                }
            tasks = self.list_tasks(sample["id"])
            entry["tasks"] = [
                {"task_id": item["task_id"], "status": item["status"],
                 "basis": item["basis"],
                 "dispatched_at": item["dispatched_at"],
                 "gap_start_hint": item["receipt"]["gap_start_hint"]}
                for item in tasks
            ]
            entry["open_tasks"] = sum(
                1 for item in tasks if item["status"] in ("待补证", "已补证"))
            items.append(entry)
        return items

    def has_uncovered_gaps(self, sample_id: int) -> bool:
        """样本签收/确认闸门：仍有实际缺段时返回 True，缺段不得作为通过依据。"""
        snapshot = self.evaluate_sample(sample_id)
        if not snapshot.get("evaluable"):
            return False
        return bool(snapshot["gap_intervals"])


def _subtract(window: Interval, covered: list[Interval]) -> list[Interval]:
    """窗口减去已覆盖并集，返回剩余区间。"""
    missing: list[Interval] = []
    cursor = window.start
    for item in covered:
        if item.start > cursor:
            missing.append(Interval(cursor, item.start))
        cursor = max(cursor, item.end)
    if cursor < window.end:
        missing.append(Interval(cursor, window.end))
    return [item for item in missing if item.minutes > 0]


coverage_service = CoverageService()
