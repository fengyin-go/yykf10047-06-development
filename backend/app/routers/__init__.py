"""业务路由汇总：温控覆盖复核为专用路由，需排在通用资源路由之前，
否则 /api/coverage 会被 /api/{module} 动态路径抢先匹配。"""
from __future__ import annotations

from app.routers import coverage, resource

ROUTERS = [coverage, resource]
