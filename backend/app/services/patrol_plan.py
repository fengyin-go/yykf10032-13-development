"""巡检计划领域服务：已确认计划可批量生成日任务，并按设备+时段发放排程回执。

排班规则：
- 仅「已确认」计划能生成可签到日任务；草稿、待确认、已终止一律拒绝。
- 同一台设备、同一任务日期、同一时段最多只能有一张可签到（待签到/巡检中）任务。
- 争用按到达顺序裁决：先到者拿到回执成为可签到任务，后到者落成「排班冲突」记录。
- 同批中个别设备被占用不影响其他设备，其余可执行设备照常排成日任务。
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService

# 可签到或已正式承诺的班次，都会占用对应设备的时段。
ACTIVE_TASK_STATUS = {"待签到", "巡检中"}
SLOT_SEPARATORS = ("-", "—", "~", "～")


class PatrolPlanService(BaseModuleService):
    MODULE = "patrol_plan"
    ENTITY = "计划单"
    OPERATION_TERM = "确认计划"
    LIST_FIELDS = ["巡检区域", "巡检周期", "负责班组", "计划开始", "计划结束",
                   "巡检内容", "标准要求", "巡检类别", "主管确认", "备注说明"]
    REQUIRED_FIELDS = ["巡检区域", "巡检周期", "负责班组"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已终止"]
    ACTION_RULES = {"确认计划": "已确认", "调整周期": "待确认", "终止计划": "已终止"}
    NEGATIVE_ACTIONS = []

    # 批量排班整体串行化，保证东线/西线并发申请时按到达顺序裁决。
    _schedule_lock = threading.Lock()

    def generate_daily_tasks(
        self,
        plan_id: int,
        task_date: str,
        items: list[dict[str, str]],
    ) -> dict[str, Any]:
        """按计划批量生成日任务，返回每台设备的排班结果（排程回执）。"""
        plan = self.store.find(self.MODULE, plan_id)
        if plan is None:
            return {"ok": False, "message": f"计划单 {plan_id} 不存在或已归档",
                    "plan_id": plan_id, "task_date": task_date, "receipts": [], "rejected": []}

        if plan.get("status") != "已确认":
            # 草稿、待确认、已终止的计划不能生成可签到日任务，整单拒绝。
            rejected = [{
                "equipment": str(item.get("equipment", "")).strip(),
                "slot": str(item.get("slot", "")).strip(),
                "result": "无法排班",
                "reason": f"计划状态为「{plan.get('status')}」，仅已确认计划可生成可签到日任务",
            } for item in items]
            return {
                "ok": False,
                "message": f"计划单 {plan_id} 当前状态「{plan.get('status')}」，不能生成可签到日任务",
                "plan_id": plan_id, "task_date": task_date,
                "plan_status": plan.get("status"), "receipts": [], "rejected": rejected,
            }

        if not task_date.strip():
            return {"ok": False, "message": "任务日期不能为空",
                    "plan_id": plan_id, "task_date": task_date, "receipts": [], "rejected": []}

        equipment_codes = {
            str(row.get("设备编号", "")) for row in self.store.rows("equipment")
        }
        batch_no = "BATCH-" + datetime.now().strftime("%Y%m%d%H%M%S%f")
        receipts: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []

        with self._schedule_lock:
            task_rows = self.store.rows("patrol_task")
            next_id = max((int(row.get("id", 0)) for row in task_rows), default=0) + 1
            seen_in_batch: set[tuple[str, str]] = set()

            for item in items:
                equipment = str(item.get("equipment", "")).strip()
                slot = self._normalize_slot(str(item.get("slot", "")).strip())
                start, end = self._split_slot(slot)

                if not equipment or not slot:
                    rejected.append({"equipment": equipment, "slot": slot,
                                     "result": "无法排班", "reason": "设备编号或排班时段为空"})
                    continue
                if equipment not in equipment_codes:
                    rejected.append({"equipment": equipment, "slot": slot,
                                     "result": "无法排班", "reason": "设备台账中不存在该设备"})
                    continue
                if start is None:
                    rejected.append({"equipment": equipment, "slot": slot,
                                     "result": "无法排班", "reason": "排班时段格式应为 开始-结束，如 08:00-10:00"})
                    continue
                if (equipment, slot) in seen_in_batch:
                    rejected.append({"equipment": equipment, "slot": slot,
                                     "result": "无法排班", "reason": "同一批次对该设备同一时段重复申请"})
                    continue

                occupier = self._find_occupier(equipment, task_date, slot)
                seen_in_batch.add((equipment, slot))

                if occupier is not None:
                    # 该设备时段已被可签到/已承诺班次占用：登记冲突，不发回执，不影响同批其他设备。
                    conflict_row = self._build_task_row(
                        next_id, plan, equipment, task_date, slot, start, end, batch_no,
                        result="排班冲突", receipt_no="",
                        remark=f"与任务单 {occupier.get('id')}（回执 {occupier.get('排程回执') or '无'}）时段冲突")
                    conflict_row["冲突时段"] = slot
                    conflict_row["占用任务"] = self._occupier_brief(occupier)
                    task_rows.append(conflict_row)
                    next_id += 1
                    rejected.append({
                        "equipment": equipment, "slot": slot, "result": "排班冲突",
                        "reason": f"设备 {equipment} 在 {task_date} {slot} 已被任务单 "
                                  f"{occupier.get('id')} 占用，同设备同时段仅允许一张可签到任务",
                        "task_id": conflict_row["id"],
                        "occupier_task_id": occupier.get("id"),
                        "occupier_receipt": occupier.get("排程回执", ""),
                    })
                    continue

                receipt_no = f"SCH-{task_date.replace('-', '')}-{next_id:04d}"
                task = self._build_task_row(
                    next_id, plan, equipment, task_date, slot, start, end, batch_no,
                    result="可签到", receipt_no=receipt_no,
                    remark=f"由已确认计划 {plan_id} 批量排班生成，凭回执 {receipt_no} 签到")
                task["冲突时段"] = ""
                task["占用任务"] = None
                task_rows.append(task)
                receipts.append({
                    "receipt_no": receipt_no,
                    "task_id": task["id"],
                    "plan_id": plan_id,
                    "plan_ref": task["关联计划"],
                    "equipment": equipment,
                    "task_date": task_date,
                    "slot": slot,
                    "team": task["执行人员"],
                    "result": "可签到",
                    "inspection_kind": task["巡检类别"],
                    "supervisor_confirmation": task["主管确认"],
                })
                next_id += 1

        message = (f"批量排班完成：{len(receipts)} 台设备生成可签到日任务"
                   f"（{sum(1 for r in rejected if r['result'] == '排班冲突')} 台时段冲突，"
                   f"{sum(1 for r in rejected if r['result'] == '无法排班')} 台无法排班）")
        return {
            "ok": True, "message": message, "plan_id": plan_id, "task_date": task_date,
            "plan_status": plan.get("status"), "batch_no": batch_no,
            "receipts": receipts, "rejected": rejected,
        }

    def _build_task_row(
        self, task_id: int, plan: dict[str, Any], equipment: str, task_date: str,
        slot: str, start: str, end: str, batch_no: str,
        *, result: str, receipt_no: str, remark: str,
    ) -> dict[str, Any]:
        is_conflict = result == "排班冲突"
        return {
            "id": task_id,
            "status": "排班冲突" if is_conflict else "待签到",
            "pending": not is_conflict,
            "abnormal": is_conflict,
            "关联计划": f"PLAN-{int(plan.get('id', 0)):03d}",
            "计划ID": int(plan.get("id", 0)),
            "巡检设备": equipment,
            "任务日期": task_date,
            "执行人员": plan.get("负责班组", ""),
            "负责班组": plan.get("负责班组", ""),
            "开始时间": start,
            "结束时间": end,
            "排班时段": slot,
            "任务状态": "排班冲突" if is_conflict else "待签到",
            "排程回执": receipt_no,
            "排班结果": result,
            "排班批次": batch_no,
            "巡检类别": plan.get("巡检类别", "常规巡检"),
            "主管确认": plan.get("主管确认", ""),
            "备注说明": remark,
        }

    def _find_occupier(
        self, equipment: str, task_date: str, slot: str,
    ) -> dict[str, Any] | None:
        for row in self.store.rows("patrol_task"):
            if (str(row.get("巡检设备", "")) == equipment
                    and str(row.get("任务日期", "")) == task_date
                    and str(row.get("排班时段", "")) == slot
                    and row.get("status") in ACTIVE_TASK_STATUS):
                return row
        return None

    @staticmethod
    def _occupier_brief(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "task_id": row.get("id"),
            "receipt_no": row.get("排程回执", ""),
            "plan_ref": row.get("关联计划", ""),
            "team": row.get("负责班组", row.get("执行人员", "")),
            "slot": row.get("排班时段", ""),
        }

    @staticmethod
    def _normalize_slot(slot: str) -> str:
        for sep in SLOT_SEPARATORS[1:]:
            slot = slot.replace(sep, "-")
        return slot.replace(" ", "")

    @staticmethod
    def _split_slot(slot: str) -> tuple[str | None, str | None]:
        if "-" not in slot:
            return None, None
        start, _, end = slot.partition("-")
        if not start or not end:
            return None, None
        return start, end
