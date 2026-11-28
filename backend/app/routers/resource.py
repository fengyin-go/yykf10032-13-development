"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务，含跨模块数据流管理。"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import (
    ActionPayload, ActionResult, BatchSchedulePayload, CheckInResult, EntryPayload,
    PageResult, ReceiptCheckInPayload,
)
from app.services import service_for
from app.services.data_flow import DATA_FLOWS
from app.services.patrol_plan import PatrolPlanService
from app.services.patrol_task import PatrolTaskService

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


# ======== 巡检计划批量排班与排程回执 ========
# 具体路径必须声明在 /{module}/{entry_id} 动态路由之前，否则会被通配匹配。

@router.post("/patrol_plan/schedule/batch")
def batch_schedule(payload: BatchSchedulePayload) -> dict[str, Any]:
    """调度员多选设备和排班时段，从已确认计划批量生成日任务并领取排程回执。"""
    service = service_for("patrol_plan")
    assert isinstance(service, PatrolPlanService)
    items = [item.model_dump() for item in payload.items]
    return service.generate_daily_tasks(payload.plan_id, payload.task_date.strip(), items)


@router.post("/patrol_task/check-in")
def check_in_by_receipt(payload: ReceiptCheckInPayload) -> CheckInResult:
    """班组凭排程回执签到：服务端核验回执对应的设备和班次，冲突/重复签到一律拒绝。"""
    service = service_for("patrol_task")
    assert isinstance(service, PatrolTaskService)
    entry, message, detail, success = service.check_in_by_receipt(
        payload.receipt_no, payload.team)
    return CheckInResult(
        ok=success, message=message, entry=entry,
        detail=detail or None,
    )


@router.get("/patrol_task/receipts/{receipt_no}")
def get_receipt_detail(receipt_no: str) -> dict[str, Any]:
    """按排程回执打开巡检任务详情：含资格、冲突时段与同批剩余可巡设备。"""
    service = service_for("patrol_task")
    assert isinstance(service, PatrolTaskService)
    detail = service.receipt_detail(receipt_no)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"排程回执 {receipt_no} 查无对应巡检任务")
    return detail


@router.get("/patrol_task/{task_id}/detail")
def get_task_detail(task_id: int) -> dict[str, Any]:
    """打开巡检任务详情页：冲突任务也能查到冲突时段和这批还剩哪些设备可以巡。"""
    service = service_for("patrol_task")
    assert isinstance(service, PatrolTaskService)
    detail = service.task_detail(task_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"任务单 {task_id} 不存在或已归档")
    return detail


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message = service.run_action(entry_id, payload.action.strip())
    return ActionResult(ok=entry is not None, message=message, entry=entry)


# ======== 跨模块数据流接口 ========

@router.get("/data-flows", response_model=list[dict])
def list_data_flows() -> list[dict[str, Any]]:
    """列出所有跨模块数据流定义。"""
    return [
        {"key": key, "name": flow["name"], "desc": flow["desc"],
         "source": flow["source"], "target": flow["target"]}
        for key, flow in DATA_FLOWS.items()
    ]


@router.get("/data-flows/{flow_key}", response_model=dict)
def get_data_flow(flow_key: str) -> dict[str, Any]:
    """查看单条数据流的详情。"""
    flow = DATA_FLOWS.get(flow_key)
    if flow is None:
        raise HTTPException(status_code=404, detail=f"数据流 {flow_key} 不存在")
    return {"key": flow_key, "name": flow["name"], "desc": flow["desc"],
            "source": flow["source"], "target": flow["target"]}


@router.post("/data-flows/{flow_key}/dry-run", response_model=ActionResult)
def dry_run_data_flow(flow_key: str, payload: dict[str, Any]) -> ActionResult:
    """对指定数据流执行干跑（不修改 store，仅返回理论结果描述）。"""
    flow = DATA_FLOWS.get(flow_key)
    if flow is None:
        return ActionResult(ok=False, message=f"数据流 {flow_key} 不存在")
    return ActionResult(
        ok=True,
        message=f"数据流「{flow['name']}」干跑完成：{flow['desc']}",
        entry={"source_module": flow["source"], "target_module": flow["target"],
               "input_entity_id": payload.get("entry_id")})
