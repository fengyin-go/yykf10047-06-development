"""统一时钟：业务时间一律从这里取，测试可单点替换以便复现补录与签收的时序。"""
from __future__ import annotations

from datetime import datetime


def now() -> datetime:
    """当前业务时间（本地时区、秒级精度）。"""
    return datetime.now().replace(microsecond=0)


def now_text() -> str:
    return now().isoformat(timespec="seconds")
