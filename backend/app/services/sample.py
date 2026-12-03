"""样本登记领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

样本保存区间（入库时间/移出时间）是温控覆盖判定的实际交接范围；
仍有温控缺段时不允许执行“样本确认”，缺段不得作为通过依据。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.coverage_engine import parse_minutes


class SampleService(BaseModuleService):
    MODULE = "sample"
    ENTITY = "样本"
    OPERATION_TERM = "样本确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "样本编号", "样本类型", "采集日期", "保存条件", "负责人",
        "入库时间", "移出时间", "附注",
    ]
    REQUIRED_FIELDS = ["样本编号", "样本类型", "采集日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"样本确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values):
        entry, missing = super()._create_entry(values)
        if entry is None:
            return entry, missing
        error = self._validate_window(entry)
        if error:
            # 基类已把行追加进列表，校验失败需回滚，避免落入无效保存区间。
            rows = self._current_rows()
            rows[:] = [row for row in rows if row["id"] != entry["id"]]
            return None, [error]
        return entry, []

    def _run_action(self, entry_id: int, action: str):
        if action == "样本确认":
            entry = self.get_entry(entry_id)
            if entry is not None:
                window_error = self._validate_window(entry)
                if window_error:
                    return None, window_error
                # 延迟导入避免服务注册表初始化阶段的循环依赖。
                from app.services.coverage import coverage_service
                if coverage_service.has_uncovered_gaps(entry_id):
                    snapshot = coverage_service.evaluate_sample(entry_id)
                    gaps = "、".join(
                        f"{item['start']}-{item['end']}"
                        for item in snapshot["gap_intervals"]
                    )
                    return None, (
                        "保存区间内仍有温控缺段，不能样本确认；缺段："
                        f"{gaps}（缺段不得作为通过依据，请先补日志并完成补证）"
                    )
        return super()._run_action(entry_id, action)

    @staticmethod
    def _validate_window(entry) -> str | None:
        start_text = entry.get("入库时间")
        end_text = entry.get("移出时间")
        if not start_text and not end_text:
            return None
        start = parse_minutes(start_text)
        end = parse_minutes(end_text)
        if start is None or end is None:
            return "入库时间和移出时间需同时填写 HH:MM 格式"
        if end <= start:
            return "移出时间必须晚于入库时间"
        return None

    def _current_rows(self):
        from app.store import store
        return store.rows(self.MODULE)
