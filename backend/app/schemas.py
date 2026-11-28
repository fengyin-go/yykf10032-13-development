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


class ScheduleItem(BaseModel):
    """批量排班中的单台设备申请：设备编号 + 排班时段（开始时间-结束时间）。"""
    equipment: str
    slot: str


class BatchSchedulePayload(BaseModel):
    """调度员在巡检计划工作台发起的批量排班请求。"""
    plan_id: int
    task_date: str
    items: list[ScheduleItem]


class ReceiptCheckInPayload(BaseModel):
    """班组依据排程回执发起的签到请求。"""
    receipt_no: str
    team: str | None = None


class CheckInResult(ActionResult):
    """签到结果：失败时附带冲突时段、占用班次和同批剩余可巡设备，供详情页展示。"""
    detail: dict[str, Any] | None = None
