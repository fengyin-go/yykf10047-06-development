"""温控日志领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

温控日志以区间（日志开始/日志结束）参与覆盖判定，登记时自动写入“入账时间”，
用于区分正报与补报、并固化反馈打开时实际采用了哪些日志。
"""
from __future__ import annotations

from app.clock import now_text
from app.services.base import BaseModuleService
from app.services.coverage_engine import parse_minutes


class TemperatureService(BaseModuleService):
    MODULE = "temperature"
    ENTITY = "温控日志"
    OPERATION_TERM = "温控确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "记录时间", "日志开始", "日志结束", "入账时间",
        "设定温度", "实际温度", "调节状态", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["日志开始", "日志结束", "设定温度", "实际温度"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"温控确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values):
        entry, missing = super()._create_entry(values)
        if entry is None:
            return entry, missing
        start = parse_minutes(entry.get("日志开始"))
        end = parse_minutes(entry.get("日志结束"))
        if start is None or end is None or end <= start:
            from app.store import store
            rows = store.rows(self.MODULE)
            rows[:] = [row for row in rows if row["id"] != entry["id"]]
            return None, ["日志开始/日志结束需为 HH:MM，且结束时间晚于开始时间"]
        # 记录时间缺省时与日志开始对齐；入账时间由服务端时钟生成，不接受前端传入。
        if not entry.get("记录时间"):
            entry["记录时间"] = entry["日志开始"]
        entry["入账时间"] = now_text()
        return entry, []
