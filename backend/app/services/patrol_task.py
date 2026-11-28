"""巡检任务领域服务：班组凭排程回执签到，并按设备/班次核验可签到资格。

签到规则：
- 只有「待签到」任务可凭排程回执进入「巡检中」；回执必须与任务上的设备和班次匹配。
- 「排班冲突」任务没有可签到回执，签到直接拒绝，并回传冲突时段与同批剩余可巡设备。
- 已进入「巡检中」或「已完成」的班次属于已生效班次，重复签到不能覆盖既有状态。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class PatrolTaskService(BaseModuleService):
    MODULE = "patrol_task"
    ENTITY = "任务单"
    OPERATION_TERM = "签到巡检"
    LIST_FIELDS = ["关联计划", "巡检设备", "任务日期", "负责班组", "执行人员", "开始时间", "结束时间",
                   "排班时段", "任务状态", "排程回执", "排班结果", "冲突时段", "备注说明"]
    REQUIRED_FIELDS = ["关联计划", "巡检设备", "任务日期"]
    STATUS_ORDER = ["草稿", "待签到", "巡检中", "已完成", "排班冲突"]
    ACTION_RULES = {"签到巡检": "巡检中", "申请延期": "待签到", "提交结果": "已完成"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = self.store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "签到巡检":
            return self._guard_check_in(entry)

        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def check_in_by_receipt(
        self, receipt_no: str, team: str | None = None,
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any], bool]:
        """按排程回执核验设备和班次后签到。

        返回 (任务, 提示, 附加详情, 是否签到成功)；拒绝时任务保持原状态回传。
        """
        receipt_no = (receipt_no or "").strip()
        if not receipt_no:
            return None, "排程回执不能为空", {}, False

        entry = next(
            (row for row in self.store.rows(self.MODULE)
             if str(row.get("排程回执", "")) == receipt_no),
            None,
        )
        if entry is None:
            return None, f"排程回执 {receipt_no} 查无对应巡检任务", {}, False

        team = (team or "").strip()
        if team and str(entry.get("负责班组", entry.get("执行人员", ""))) != team:
            return None, (f"回执 {receipt_no} 属于班组「"
                          f"{entry.get('负责班组', entry.get('执行人员', ''))}」，"
                          f"班组「{team}」无权办理该任务"), {}, False

        located = entry
        guarded, message = self._guard_check_in(entry)
        if guarded is None:
            # 拒绝场景（冲突/已生效/重复签到）：回传原任务记录（状态未改动），
            # 前端可据此打开详情页；ok 由显式成功标志判定为 False。
            detail = self._build_detail(located) if located.get("status") == "排班冲突" else {}
            return located, message, detail, False
        return guarded, message, {}, True

    def _guard_check_in(
        self, entry: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        status = entry.get("status")

        if status == "排班冲突":
            return None, (f"任务单 {entry.get('id')} 在 {entry.get('任务日期')} "
                          f"{entry.get('冲突时段') or entry.get('排班时段')} 排班冲突，"
                          "未取得可签到回执，不能进入巡检中")
        if status in ("巡检中", "已完成"):
            return None, (f"任务单 {entry.get('id')} 的班次已生效（{status}），"
                          "重复签到不能覆盖已生效班次")
        if status != "待签到":
            return None, f"任务单 {entry.get('id')} 当前状态「{status}」，不可签到"
        if not str(entry.get("排程回执", "")).strip():
            # 历史示例任务没有排程回执，保留旧的动作签到入口；批量排班生成的任务必带回执。
            entry["status"] = "巡检中"
            entry["任务状态"] = "巡检中"
            entry["pending"] = False
            return entry, f"任务单 {entry.get('id')} 已签到巡检，进入巡检中"

        entry["status"] = "巡检中"
        entry["任务状态"] = "巡检中"
        entry["pending"] = False
        return entry, (f"回执 {entry['排程回执']} 核验通过：设备 {entry.get('巡检设备')} "
                       f"{entry.get('任务日期')} {entry.get('排班时段')} 班次已签到，进入巡检中")

    def receipt_detail(self, receipt_no: str) -> dict[str, Any] | None:
        """按排程回执打开巡检任务详情：回执信息、冲突时段、同批剩余可巡设备与计划资格。"""
        receipt_no = (receipt_no or "").strip()
        if not receipt_no:
            return None
        entry = next(
            (row for row in self.store.rows(self.MODULE)
             if str(row.get("排程回执", "")) == receipt_no),
            None,
        )
        if entry is None:
            return None
        return self._build_detail(entry)

    def task_detail(self, task_id: int) -> dict[str, Any] | None:
        entry = self.store.find(self.MODULE, task_id)
        if entry is None:
            return None
        return self._build_detail(entry)

    def _build_detail(self, entry: dict[str, Any]) -> dict[str, Any]:
        detail: dict[str, Any] = {
            "task_id": entry.get("id"),
            "receipt_no": entry.get("排程回执", ""),
            "plan_ref": entry.get("关联计划", ""),
            "plan_id": entry.get("计划ID"),
            "equipment": entry.get("巡检设备", ""),
            "task_date": entry.get("任务日期", ""),
            "slot": entry.get("排班时段", ""),
            "team": entry.get("负责班组", entry.get("执行人员", "")),
            "status": entry.get("status"),
            "schedule_result": entry.get("排班结果", ""),
            "inspection_kind": entry.get("巡检类别", ""),
            "supervisor_confirmation": entry.get("主管确认", ""),
            "checkin_allowed": entry.get("status") == "待签到",
        }
        if entry.get("status") == "排班冲突":
            detail.update(self._conflict_detail(entry))
        else:
            detail["conflict_slot"] = ""
            detail["occupier"] = None
            detail["batch_remaining"] = self._batch_remaining(entry)
        return detail

    def _conflict_detail(self, entry: dict[str, Any]) -> dict[str, Any]:
        batch = entry.get("排班批次", "")
        # 同批其余拿到可签到资格的设备都列出，附带当前状态（待签到/巡检中/已完成），
        # 即使已经开巡也仍属于这批可执行的设备。
        remaining = [
            {
                "task_id": row.get("id"),
                "receipt_no": row.get("排程回执", ""),
                "equipment": row.get("巡检设备", ""),
                "slot": row.get("排班时段", ""),
                "status": row.get("status"),
            }
            for row in self.store.rows(self.MODULE)
            if row.get("排班批次") == batch
            and row.get("id") != entry.get("id")
            and row.get("status") != "排班冲突"
        ]
        return {
            "conflict_slot": entry.get("冲突时段") or entry.get("排班时段", ""),
            "occupier": entry.get("占用任务"),
            "batch_remaining": remaining,
        }

    def _batch_remaining(self, entry: dict[str, Any]) -> list[dict[str, Any]]:
        batch = entry.get("排班批次", "")
        return [
            {
                "task_id": row.get("id"),
                "receipt_no": row.get("排程回执", ""),
                "equipment": row.get("巡检设备", ""),
                "slot": row.get("排班时段", ""),
                "status": row.get("status"),
            }
            for row in self.store.rows(self.MODULE)
            if row.get("排班批次") == batch
            and row.get("id") != entry.get("id")
            and row.get("status") == "待签到"
        ]
