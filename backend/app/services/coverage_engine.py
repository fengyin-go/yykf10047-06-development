"""温控覆盖判定纯函数：区间裁剪、并集去重、缺段与覆盖时长计算。

口径版本 TEMP-COVERAGE-V1：
1. 以样本实际交接范围（入库时间—移出时间）为保存区间；
2. 每份温控日志按 [日志开始, 日志结束) 取值，先裁剪到保存区间内；
3. 交叠的日志片段合并为并集，同一分钟只计入一次覆盖，不重复计时；
4. 保存区间内未被任何日志覆盖的部分逐段列为“缺段”，缺段不得作为通过依据；
5. 覆盖判定：缺段为空才允许通过，只要存在缺段即判“未通过”。

时间一律换算为整数分钟（闭开区间 [start, end)），避免浮点误差。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable

CRITERIA_VERSION = "TEMP-COVERAGE-V1"
CRITERIA_TEXT = (
    "按样本入库至移出的实际交接范围，将温控日志区间裁剪后取并集，"
    "交叠片段不重复计时；保存区间内未覆盖时间逐段列为缺段，存在缺段即不得通过。"
)


@dataclass(frozen=True)
class Interval:
    start: int  # 含
    end: int    # 不含

    @property
    def minutes(self) -> int:
        return max(0, self.end - self.start)


def parse_minutes(value: Any) -> int | None:
    """把 'HH:MM'、'YYYY-MM-DDTHH:MM' 或 datetime 解析为分钟数（相对当天零点）。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.hour * 60 + value.minute
    text = str(value).strip()
    if not text:
        return None
    try:
        if "T" in text or " " in text:
            text = text.replace(" ", "T")
            parsed = datetime.fromisoformat(text)
            return parsed.hour * 60 + parsed.minute
        hour_text, _, minute_text = text.partition(":")
        hour = int(hour_text)
        minute = int(minute_text) if minute_text else 0
    except (ValueError, TypeError):
        return None
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        return None
    return hour * 60 + minute


def format_minutes(value: int) -> str:
    hour, minute = divmod(value, 60)
    return f"{hour:02d}:{minute:02d}"


def merge_intervals(intervals: Iterable[Interval]) -> list[Interval]:
    """合并交叠/相邻区间，返回有序并集；零长度区间丢弃。"""
    ordered = sorted((item for item in intervals if item.end > item.start),
                     key=lambda item: (item.start, item.end))
    merged: list[Interval] = []
    for item in ordered:
        if not merged or item.start > merged[-1].end:
            merged.append(item)
        elif item.end > merged[-1].end:
            merged[-1] = Interval(merged[-1].start, item.end)
    return merged


def clip_intervals(intervals: Iterable[Interval], window: Interval) -> list[Interval]:
    """把各日志区间裁剪到保存区间内，再合并去重。"""
    clipped = [
        Interval(max(item.start, window.start), min(item.end, window.end))
        for item in intervals
        if item.end > window.start and item.start < window.end
    ]
    return merge_intervals(clipped)


def gaps_within(window: Interval, covered: list[Interval]) -> list[Interval]:
    """保存区间内未被覆盖的缺段。"""
    missing: list[Interval] = []
    cursor = window.start
    for item in covered:
        if item.start > cursor:
            missing.append(Interval(cursor, item.start))
        cursor = max(cursor, item.end)
    if cursor < window.end:
        missing.append(Interval(cursor, window.end))
    return [item for item in missing if item.minutes > 0]


def _log_interval(row: dict[str, Any]) -> tuple[Interval | None, str | None]:
    start = parse_minutes(row.get("日志开始") or row.get("记录时间"))
    end = parse_minutes(row.get("日志结束"))
    if start is None:
        return None, "缺少日志开始时间"
    if end is None:
        return None, "缺少日志结束时间"
    if end <= start:
        return None, "日志结束时间必须晚于开始时间"
    return Interval(start, end), None


def evaluate_coverage(
    sample: dict[str, Any],
    logs: list[dict[str, Any]],
) -> dict[str, Any]:
    """对单个样本执行温控覆盖判定，返回可入档的完整快照字典。

    采用的日志只取状态非“已撤回”、且与保存区间有交集的温控日志；
    每条采用日志同时记录裁剪前的原始区间与裁剪后实际计入的区间，便于回查。
    """
    window_start = parse_minutes(sample.get("入库时间"))
    window_end = parse_minutes(sample.get("移出时间"))
    if window_start is None or window_end is None:
        return {
            "evaluable": False,
            "reason": "样本缺少入库时间或移出时间，无法确定保存区间",
            "criteria_version": CRITERIA_VERSION,
            "criteria_text": CRITERIA_TEXT,
            "window": None,
            "adopted_logs": [],
            "rejected_logs": [],
            "covered_intervals": [],
            "gap_intervals": [],
            "window_minutes": 0,
            "covered_minutes": 0,
            "missing_minutes": 0,
            "verdict": "不可判定",
        }
    if window_end <= window_start:
        return {
            "evaluable": False,
            "reason": "移出时间必须晚于入库时间",
            "criteria_version": CRITERIA_VERSION,
            "criteria_text": CRITERIA_TEXT,
            "window": None,
            "adopted_logs": [],
            "rejected_logs": [],
            "covered_intervals": [],
            "gap_intervals": [],
            "window_minutes": 0,
            "covered_minutes": 0,
            "missing_minutes": 0,
            "verdict": "不可判定",
        }

    window = Interval(window_start, window_end)
    adopted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    raw_intervals: list[Interval] = []

    for row in logs:
        if row.get("status") == "已撤回":
            rejected.append({"log_id": row.get("id"), "reason": "日志已撤回，不计入覆盖"})
            continue
        interval, error = _log_interval(row)
        if interval is None:
            rejected.append({"log_id": row.get("id"), "reason": error})
            continue
        if interval.end <= window.start or interval.start >= window.end:
            rejected.append({"log_id": row.get("id"), "reason": "与样本保存区间无交集"})
            continue
        clipped = Interval(max(interval.start, window.start),
                           min(interval.end, window.end))
        adopted.append({
            "log_id": row.get("id"),
            "raw_start": format_minutes(interval.start),
            "raw_end": format_minutes(interval.end),
            "clipped_start": format_minutes(clipped.start),
            "clipped_end": format_minutes(clipped.end),
            "posted_at": row.get("入账时间"),
            "status": row.get("status"),
        })
        raw_intervals.append(interval)

    covered = clip_intervals(raw_intervals, window)
    missing = gaps_within(window, covered)
    covered_minutes = sum(item.minutes for item in covered)
    missing_minutes = sum(item.minutes for item in missing)

    return {
        "evaluable": True,
        "reason": None,
        "criteria_version": CRITERIA_VERSION,
        "criteria_text": CRITERIA_TEXT,
        "window": {"start": format_minutes(window.start), "end": format_minutes(window.end)},
        "adopted_logs": adopted,
        "rejected_logs": rejected,
        "covered_intervals": [
            {"start": format_minutes(item.start), "end": format_minutes(item.end),
             "minutes": item.minutes}
            for item in covered
        ],
        "gap_intervals": [
            {"start": format_minutes(item.start), "end": format_minutes(item.end),
             "minutes": item.minutes}
            for item in missing
        ],
        "window_minutes": window.minutes,
        "covered_minutes": covered_minutes,
        "missing_minutes": missing_minutes,
        "verdict": "通过" if not missing else "未通过",
    }
