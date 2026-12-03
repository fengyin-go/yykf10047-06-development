# 温控覆盖判定与复核流程测试
"""端到端验证温控覆盖判定、缺段反馈、补日志事项与只增不改的复核保存。"""
from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest

from app import clock
from app.coverage_store import coverage_store
from app.services.coverage import coverage_service
from app.services.coverage_engine import (
    CRITERIA_VERSION,
    evaluate_coverage,
    format_minutes,
    merge_intervals,
    parse_minutes,
    Interval,
)
from app.services import SERVICES
from app.store import store


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    """每个用例使用独立 SQLite，并重置只增表与可控时钟。"""
    db_path = tmp_path / "case.sqlite3"
    monkeypatch.setattr(store, "path", db_path)
    # 重建通用 modules 表（含示例数据）
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)")
    from app.seed import SEED_ROWS
    import json
    with sqlite3.connect(db_path) as db:
        db.executemany(
            "INSERT OR IGNORE INTO modules VALUES (?,?)",
            [(name, json.dumps(rows, ensure_ascii=False)) for name, rows in SEED_ROWS.items()],
        )
    coverage_store.ensure_schema()

    current = {"value": datetime(2026, 12, 3, 8, 0, 0)}

    def fake_now():
        return current["value"]

    monkeypatch.setattr(clock, "now", fake_now)

    def advance(minutes: int):
        current["value"] = current["value"].replace()
        from datetime import timedelta
        current["value"] = current["value"] + timedelta(minutes=minutes)

    fake_now.advance = advance  # type: ignore[attr-defined]
    return fake_now


sample_svc = SERVICES["sample"]
temp_svc = SERVICES["temperature"]


def make_sample(clock_fixture, code="SAMP-T01", **overrides):
    values = {
        "样本编号": code,
        "样本类型": "血样",
        "采集日期": "2026-12-03",
        "保存条件": "2-8℃冷藏",
        "负责人": "实验员甲",
        "入库时间": "09:00",
        "移出时间": "11:00",
    }
    values.update(overrides)
    entry, missing = sample_svc.create_entry(values)
    assert not missing, missing
    return entry


def make_log(start, end, clock_fixture, **overrides):
    values = {
        "日志开始": start,
        "日志结束": end,
        "设定温度": "4℃",
        "实际温度": "4.2℃",
        "调节状态": "正常",
        "负责人": "值班员",
    }
    values.update(overrides)
    entry, missing = temp_svc.create_entry(values)
    assert not missing, missing
    return entry


# ---------------- 纯函数：口径与去重 ----------------
class TestCoverageEngine:
    def test_parse_and_format(self):
        assert parse_minutes("09:00") == 540
        assert parse_minutes("2026-12-03T10:30") == 630
        assert format_minutes(630) == "10:30"
        assert parse_minutes("bad") is None

    def test_merge_overlap_no_double_count(self):
        merged = merge_intervals([Interval(540, 610), Interval(600, 630)])
        assert merged == [Interval(540, 630)]
        assert sum(i.minutes for i in merged) == 90

    def test_ninety_minutes_story(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        make_log("10:00", "10:30", isolated_db)
        snap = evaluate_coverage(sample, store.rows("temperature"))
        assert snap["evaluable"]
        assert snap["covered_minutes"] == 90          # 交叠 10 分钟不重复
        assert snap["missing_minutes"] == 30
        assert snap["gap_intervals"] == [
            {"start": "10:30", "end": "11:00", "minutes": 30}]
        assert snap["verdict"] == "未通过"
        assert snap["criteria_version"] == CRITERIA_VERSION

    def test_clip_and_full_coverage(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("08:30", "11:30", isolated_db)  # 超出保存区间需裁剪
        snap = evaluate_coverage(sample, store.rows("temperature"))
        assert snap["covered_minutes"] == 120
        assert snap["gap_intervals"] == []
        assert snap["verdict"] == "通过"

    def test_withdrawn_log_excluded(self, isolated_db):
        sample = make_sample(isolated_db)
        log = make_log("09:00", "11:00", isolated_db)
        temp_svc.run_action(log["id"], "撤回记录")
        snap = evaluate_coverage(sample, store.rows("temperature"))
        assert snap["verdict"] == "未通过"
        assert snap["missing_minutes"] == 120


# ---------------- 业务故事：反馈、补录、派事、补证 ----------------
class TestFeedbackAndTasks:
    def test_feedback_snapshot_immutable_after_supplement(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        # 复核员打开缺段反馈（只到 10:10）
        fb, err = coverage_service.open_feedback(sample["id"], "复核员", request_id="REQ-1")
        assert not err
        assert fb["snapshot"]["gap_intervals"] == [
            {"start": "10:10", "end": "11:00", "minutes": 50}]
        assert [log["log_id"] for log in fb["snapshot"]["adopted_logs"]]
        # 之后 10:00-10:30 补报日志入账
        isolated_db.advance(60)
        make_log("10:00", "10:30", isolated_db)
        # 原反馈的缺段判断仍停留在补录前
        again = coverage_service.get_feedback(fb["feedback_id"])
        assert again["snapshot"]["gap_intervals"] == [
            {"start": "10:10", "end": "11:00", "minutes": 50}]
        # 当前实时判定已变为 10:30 起缺
        current = coverage_service.evaluate_sample(sample["id"])
        assert current["gap_intervals"] == [
            {"start": "10:30", "end": "11:00", "minutes": 30}]

    def test_idempotent_request_recovers_same_feedback(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        first, _ = coverage_service.open_feedback(sample["id"], "复核员", request_id="REQ-X")
        # 模拟复核回包中断后用同一请求恢复
        recovered, _ = coverage_service.open_feedback(sample["id"], "复核员", request_id="REQ-X")
        assert recovered["feedback_id"] == first["feedback_id"]
        assert recovered["reused_request"] is True
        assert recovered["snapshot"]["adopted_log_rows"][0]["日志开始"] == "09:00"

    def test_sign_once_and_never_rewrite(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        fb, _ = coverage_service.open_feedback(sample["id"], "复核员", request_id="REQ-S")
        signed, _ = coverage_service.sign_feedback(fb["feedback_id"], "复核员")
        assert signed["signed"] is True
        assert signed["signed_at"]
        # 重复签收被拒
        again, err = coverage_service.sign_feedback(fb["feedback_id"], "复核员")
        assert again is None and "不能重复签收" in err
        # 签收后补录日志，反馈正文与事件都不变
        make_log("10:00", "10:30", isolated_db)
        view = coverage_service.get_feedback(fb["feedback_id"])
        assert view["signed"] is True
        assert len(view["events"]) == 2  # 打开 + 签收
        assert view["snapshot"]["gap_intervals"][0]["start"] == "10:10"

    def test_dispatch_basis_feedback_vs_current(self, isolated_db):
        sample = make_sample(isolated_db)
        first_log = make_log("09:00", "10:10", isolated_db)
        fb, _ = coverage_service.open_feedback(sample["id"], "复核员", request_id="REQ-D")
        # 补录与签收交叠：反馈尚未签收，补报日志先入账
        isolated_db.advance(30)
        second_log = make_log("10:00", "10:30", isolated_db)
        # 按反馈口径派事：待补从 10:10 开始
        task_fb, err = coverage_service.dispatch_task(
            sample["id"], "值班员", basis="feedback", feedback_id=fb["feedback_id"])
        assert not err
        assert task_fb["receipt"]["gap_start_hint"] == "10:10"
        assert task_fb["receipt"]["basis_label"] == "按缺段反馈（补录前判断）"
        adopted_ids = {log["log_id"] for log in task_fb["receipt"]["adopted_logs"]}
        assert first_log["id"] in adopted_ids and second_log["id"] not in adopted_ids
        # 按当前实际口径派事：待补从 10:30 开始，且采用两条日志
        task_now, err = coverage_service.dispatch_task(
            sample["id"], "值班员", basis="current")
        assert not err
        assert task_now["receipt"]["gap_start_hint"] == "10:30"
        assert {log["log_id"] for log in task_now["receipt"]["adopted_logs"]} == {
            first_log["id"], second_log["id"]}
        assert task_now["dispatched_at"] >= task_fb["dispatched_at"]

    def test_dispatch_rejected_when_no_gap(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "11:00", isolated_db)
        task, err = coverage_service.dispatch_task(sample["id"], "值班员", basis="current")
        assert task is None and "没有需要补日志的缺段" in err

    def test_evidence_must_cover_dispatched_gap(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        task, _ = coverage_service.dispatch_task(sample["id"], "值班员", basis="current")
        # 只补 10:10-10:20，缺段未补齐，应拒绝并指出仍缺时间
        weak = make_log("10:10", "10:20", isolated_db)
        result, err = coverage_service.submit_evidence(task["task_id"], [weak["id"]], "值班员")
        assert result is None and "10:20-11:00" in err
        assert coverage_service.get_task(task["task_id"])["status"] == "待补证"
        # 补齐剩余部分
        rest = make_log("10:20", "11:00", isolated_db)
        done, err = coverage_service.submit_evidence(
            task["task_id"], [weak["id"], rest["id"]], "值班员")
        assert not err
        assert done["status"] == "已补证"
        assert set(done["evidence_log_ids"]) == {weak["id"], rest["id"]}

    def test_confirm_is_separate_step(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        task, _ = coverage_service.dispatch_task(sample["id"], "值班员", basis="current")
        # 未补证不能确认
        result, err = coverage_service.confirm_task(task["task_id"], "值班员")
        assert result is None and "补证未完成不能确认" in err
        fill = make_log("10:10", "11:00", isolated_db)
        coverage_service.submit_evidence(task["task_id"], [fill["id"]], "值班员")
        confirmed, err = coverage_service.confirm_task(task["task_id"], "值班员")
        assert not err and confirmed["status"] == "已确认"
        # 旧事项仍可查到原派发时间、原缺段和使它完成的补证
        view = coverage_service.get_task(task["task_id"])
        assert view["receipt"]["dispatched_gaps"] == [
            {"start": "10:10", "end": "11:00", "minutes": 50}]
        event_types = [e["event_type"] for e in view["events"]]
        assert event_types == ["派发", "补证", "确认"]
        evidence_event = next(e for e in view["events"] if e["event_type"] == "补证")
        assert evidence_event["payload"]["evidence_log_ids"] == [fill["id"]]

    def test_task_history_keeps_original_dispatch(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        task, _ = coverage_service.dispatch_task(sample["id"], "值班员", basis="current")
        original_dispatched_at = task["dispatched_at"]
        isolated_db.advance(15)
        fill = make_log("10:10", "11:00", isolated_db)
        coverage_service.submit_evidence(task["task_id"], [fill["id"]], "值班员")
        coverage_service.confirm_task(task["task_id"], "值班员")
        listed = coverage_service.list_tasks(sample["id"])
        assert len(listed) == 1
        assert listed[0]["dispatched_at"] == original_dispatched_at
        assert listed[0]["receipt"]["dispatched_gaps"][0]["start"] == "10:10"


# ---------------- 样本复核清单与确认闸门 ----------------
class TestChecklistAndGate:
    def test_checklist_syncs_coverage(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        coverage_service.open_feedback(sample["id"], "复核员", request_id="REQ-C")
        task, _ = coverage_service.dispatch_task(sample["id"], "值班员", basis="current")
        items = coverage_service.checklist()
        target = next(item for item in items if item["sample_id"] == sample["id"])
        assert target["coverage"]["verdict"] == "未通过"
        assert target["coverage"]["gap_intervals"][0]["start"] == "10:10"
        assert target["latest_feedback"]["feedback_id"]
        assert target["latest_feedback"]["signed"] is False
        assert target["open_tasks"] == 1
        assert target["tasks"][0]["task_id"] == task["task_id"]

    def test_sample_confirm_blocked_while_gap_exists(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        result, err = sample_svc.run_action(sample["id"], "样本确认")
        assert result is None and "温控缺段" in err and "10:10-11:00" in err
        # 补齐覆盖后才允许确认
        make_log("10:10", "11:00", isolated_db)
        confirmed, message = sample_svc.run_action(sample["id"], "样本确认")
        assert confirmed is not None and confirmed["status"] == "已确认"

    def test_sample_window_validation(self, isolated_db):
        entry, missing = sample_svc.create_entry({
            "样本编号": "SAMP-BAD", "样本类型": "血样", "采集日期": "2026-12-03",
            "入库时间": "11:00", "移出时间": "09:00",
        })
        assert entry is None
        assert "移出时间必须晚于入库时间" in missing[0]


# ---------------- 存储层：只增不改 ----------------
class TestAppendOnlyStorage:
    def test_update_and_delete_are_blocked(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        fb, _ = coverage_service.open_feedback(sample["id"], "复核员", request_id="REQ-A")
        coverage_service.sign_feedback(fb["feedback_id"], "复核员")
        conn = coverage_store._connect()
        try:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("UPDATE coverage_feedback SET opened_at=? WHERE id=?",
                             ("2030-01-01T00:00:00", fb["feedback_id"]))
                conn.commit()
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM coverage_feedback WHERE id=?",
                             (fb["feedback_id"],))
                conn.commit()
        finally:
            conn.close()

    def test_overlapping_logs_counted_once_in_checklist(self, isolated_db):
        sample = make_sample(isolated_db)
        make_log("09:00", "10:10", isolated_db)
        make_log("10:00", "10:30", isolated_db)
        target = next(i for i in coverage_service.checklist()
                      if i["sample_id"] == sample["id"])
        assert target["coverage"]["covered_minutes"] == 90
        assert target["coverage"]["missing_minutes"] == 30
