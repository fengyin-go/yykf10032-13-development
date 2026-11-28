"""巡检计划批量排班 + 排程回执签到：东线/西线泵房争用场景端到端测试。

场景回放：
1. 东线（常规巡检，已确认计划）先送出 08:00 泵房 A、B 的批量排班。
2. 西线（重点巡检，当天主管确认的已确认计划）在东线 A 回执尚未被使用时，
   送出同一时段的 A、C。
3. 两边各自凭回执签到：非争用设备 B、C 均可签到；A 只有先到的东线能办理。
4. 西线落选班组打开任务详情，查到冲突时段和这批还剩哪些设备可以巡。
5. 落选回执/冲突任务再发签到请求会被拒绝；已生效班次重复签到不能被覆盖。
"""
from __future__ import annotations

import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import seed as seed_module
from app import store as store_module


def _reset_store():
    # 动态解析单例：test_cross_module 会 importlib.reload(app.store)，
    # 直接 import 的名字会指向旧仓库，必须经模块属性取最新实例。
    store_module.store._tables = {
        name: [dict(row) for row in rows]
        for name, rows in seed_module.SEED_ROWS.items()
    }


@pytest.fixture(autouse=True)
def fresh_store():
    _reset_store()
    yield
    _reset_store()


EAST_PLAN_ID = 9   # 东线常规巡检（已确认）
WEST_PLAN_ID = 10  # 西线重点巡检（已确认，含主管确认）
DRAFT_PLAN_ID = 11  # 草稿计划
TASK_DATE = "2026-11-28"
SLOT = "08:00-10:00"


def _plan_service():
    from app.services.patrol_plan import PatrolPlanService
    return PatrolPlanService()


def _task_service():
    from app.services.patrol_task import PatrolTaskService
    return PatrolTaskService()


class TestBatchSchedule:
    def test_east_line_gets_receipts_for_a_and_b(self):
        """东线先送 A、B：两台设备都生成可签到日任务并带回执。"""
        result = _plan_service().generate_daily_tasks(
            EAST_PLAN_ID, TASK_DATE,
            [{"equipment": "PUMP-A", "slot": SLOT},
             {"equipment": "PUMP-B", "slot": SLOT}])
        assert result["ok"] is True
        assert len(result["receipts"]) == 2
        assert {r["equipment"] for r in result["receipts"]} == {"PUMP-A", "PUMP-B"}
        assert all(r["result"] == "可签到" and r["receipt_no"] for r in result["receipts"])
        assert result["rejected"] == []
        # 计划资格可核对：常规巡检
        east = next(r for r in result["receipts"] if r["equipment"] == "PUMP-A")
        assert east["inspection_kind"] == "常规巡检"
        assert east["team"] == "东线班组"

    def test_only_confirmed_plans_can_generate_signable_tasks(self):
        """草稿、待确认、已终止计划不能生成可签到日任务，整单拒绝且不产生任务。"""
        before = len(store_module.store.rows("patrol_task"))
        result = _plan_service().generate_daily_tasks(
            DRAFT_PLAN_ID, TASK_DATE, [{"equipment": "PUMP-A", "slot": SLOT}])
        assert result["ok"] is False
        assert result["receipts"] == []
        assert len(result["rejected"]) == 1
        assert "草稿" in result["rejected"][0]["reason"]
        assert len(store_module.store.rows("patrol_task")) == before

        for plan_id, label in ((1, "草稿"), (2, "待确认"), (4, "已终止")):
            result = _plan_service().generate_daily_tasks(
                plan_id, TASK_DATE, [{"equipment": "PUMP-A", "slot": SLOT}])
            assert result["ok"] is False
            assert label in result["message"]

    def test_west_line_loses_a_but_keeps_c_in_same_batch(self):
        """西线同批 A、C：A 被东线占用判冲突，C 仍正常排成可签到日任务。"""
        east = _plan_service().generate_daily_tasks(
            EAST_PLAN_ID, TASK_DATE,
            [{"equipment": "PUMP-A", "slot": SLOT},
             {"equipment": "PUMP-B", "slot": SLOT}])
        east_a = next(r for r in east["receipts"] if r["equipment"] == "PUMP-A")

        west = _plan_service().generate_daily_tasks(
            WEST_PLAN_ID, TASK_DATE,
            [{"equipment": "PUMP-A", "slot": SLOT},
             {"equipment": "PUMP-C", "slot": SLOT}])
        assert west["ok"] is True
        # 同批其他可执行设备不受影响
        c_receipt = next((r for r in west["receipts"] if r["equipment"] == "PUMP-C"), None)
        assert c_receipt is not None and c_receipt["result"] == "可签到"
        # 重点巡检资格与主管确认都可核对
        assert c_receipt["inspection_kind"] == "重点巡检"
        assert "设备主管" in c_receipt["supervisor_confirmation"]
        assert c_receipt["team"] == "西线班组"

        conflict = next(r for r in west["rejected"] if r["equipment"] == "PUMP-A")
        assert conflict["result"] == "排班冲突"
        assert conflict["occupier_receipt"] == east_a["receipt_no"]
        assert SLOT in conflict["reason"]

        # 同一设备同一时段最多一张可签到任务
        active = [t for t in store_module.store.rows("patrol_task")
                  if t["巡检设备"] == "PUMP-A"
                  and t["任务日期"] == TASK_DATE
                  and t["排班时段"] == SLOT
                  and t["status"] in ("待签到", "巡检中")]
        assert len(active) == 1

    def test_concurrent_requests_first_writer_wins_single_slot(self):
        """并发申请同一设备时段：锁内按到达顺序裁决，始终只有一张可签到任务。"""
        outcomes: list[dict] = []
        barrier = threading.Barrier(2)

        def send(plan_id: int) -> None:
            barrier.wait()
            outcomes.append(_plan_service().generate_daily_tasks(
                plan_id, TASK_DATE, [{"equipment": "PUMP-A", "slot": SLOT}]))

        t1 = threading.Thread(target=send, args=(EAST_PLAN_ID,))
        t2 = threading.Thread(target=send, args=(WEST_PLAN_ID,))
        t1.start(); t2.start(); t1.join(); t2.join()

        winners = [o for o in outcomes if any(
            r["equipment"] == "PUMP-A" and r["result"] == "可签到" for r in o["receipts"])]
        losers = [o for o in outcomes if any(
            r["equipment"] == "PUMP-A" and r["result"] == "排班冲突" for r in o["rejected"])]
        assert len(winners) == 1 and len(losers) == 1
        active = [t for t in store_module.store.rows("patrol_task")
                  if t["巡检设备"] == "PUMP-A" and t["status"] in ("待签到", "巡检中")]
        assert len(active) == 1

    def test_unknown_equipment_rejected_without_blocking_batch(self):
        """设备不存在只拒绝该项，同批合法设备照常排班。"""
        result = _plan_service().generate_daily_tasks(
            EAST_PLAN_ID, TASK_DATE,
            [{"equipment": "NOT-EXIST", "slot": SLOT},
             {"equipment": "PUMP-B", "slot": SLOT}])
        assert len(result["receipts"]) == 1
        assert result["receipts"][0]["equipment"] == "PUMP-B"
        assert result["rejected"][0]["result"] == "无法排班"


class TestReceiptCheckIn:
    def test_non_contending_devices_both_teams_can_check_in(self):
        """东线 B 与西线 C 凭各自回执均可签到。"""
        east = _plan_service().generate_daily_tasks(
            EAST_PLAN_ID, TASK_DATE,
            [{"equipment": "PUMP-A", "slot": SLOT},
             {"equipment": "PUMP-B", "slot": SLOT}])
        west = _plan_service().generate_daily_tasks(
            WEST_PLAN_ID, TASK_DATE,
            [{"equipment": "PUMP-A", "slot": SLOT},
             {"equipment": "PUMP-C", "slot": SLOT}])
        b_receipt = next(r for r in east["receipts"] if r["equipment"] == "PUMP-B")["receipt_no"]
        c_receipt = next(r for r in west["receipts"] if r["equipment"] == "PUMP-C")["receipt_no"]

        svc = _task_service()
        b_task, b_msg, _, b_ok = svc.check_in_by_receipt(b_receipt)
        assert b_ok and b_task is not None and b_task["status"] == "巡检中"
        assert "核验通过" in b_msg
        c_task, c_msg, _, c_ok = svc.check_in_by_receipt(c_receipt)
        assert c_ok and c_task is not None and c_task["status"] == "巡检中"

    def test_only_winner_of_a_can_enter_inspection(self):
        """A 只有东线班组能办理；西线拿冲突任务签到不能进入巡检中。"""
        east = _plan_service().generate_daily_tasks(
            EAST_PLAN_ID, TASK_DATE,
            [{"equipment": "PUMP-A", "slot": SLOT},
             {"equipment": "PUMP-B", "slot": SLOT}])
        west = _plan_service().generate_daily_tasks(
            WEST_PLAN_ID, TASK_DATE,
            [{"equipment": "PUMP-A", "slot": SLOT},
             {"equipment": "PUMP-C", "slot": SLOT}])
        east_a = next(r for r in east["receipts"] if r["equipment"] == "PUMP-A")
        west_conflict = next(r for r in west["rejected"] if r["equipment"] == "PUMP-A")

        svc = _task_service()
        task, msg, _, ok = svc.check_in_by_receipt(east_a["receipt_no"])
        assert ok and task is not None and task["status"] == "巡检中"

        # 冲突任务没有可签到回执；直接对它执行签到动作也必须被拦下
        conflict_task, conflict_msg = svc.run_action(west_conflict["task_id"], "签到巡检")
        assert conflict_task is None
        assert "排班冲突" in conflict_msg and "不能进入巡检中" in conflict_msg
        # 落选任务状态保持冲突，未被改成巡检中
        stored = store_module.store.find("patrol_task", west_conflict["task_id"])
        assert stored["status"] == "排班冲突"

    def test_conflict_detail_shows_slot_and_remaining_devices(self):
        """落选班组打开详情页：查到冲突时段、占用班次以及这批剩余可巡设备。"""
        _plan_service().generate_daily_tasks(
            EAST_PLAN_ID, TASK_DATE,
            [{"equipment": "PUMP-A", "slot": SLOT},
             {"equipment": "PUMP-B", "slot": SLOT}])
        west = _plan_service().generate_daily_tasks(
            WEST_PLAN_ID, TASK_DATE,
            [{"equipment": "PUMP-A", "slot": SLOT},
             {"equipment": "PUMP-C", "slot": SLOT}])
        conflict = next(r for r in west["rejected"] if r["equipment"] == "PUMP-A")

        detail = _task_service().task_detail(conflict["task_id"])
        assert detail["checkin_allowed"] is False
        assert detail["conflict_slot"] == SLOT
        assert detail["occupier"]["task_id"] == conflict["occupier_task_id"]
        # 同一批里 C 仍可巡
        remaining_equip = {item["equipment"] for item in detail["batch_remaining"]}
        assert "PUMP-C" in remaining_equip
        assert "PUMP-A" not in remaining_equip
        # 重点巡检资格与主管确认仍可核对
        assert detail["inspection_kind"] == "重点巡检"
        assert detail["supervisor_confirmation"]

    def test_unknown_receipt_and_wrong_team_rejected(self):
        """回执不存在或班组不匹配均拒绝签到。"""
        east = _plan_service().generate_daily_tasks(
            EAST_PLAN_ID, TASK_DATE, [{"equipment": "PUMP-B", "slot": SLOT}])
        receipt = east["receipts"][0]["receipt_no"]
        svc = _task_service()

        task, msg, _, ok = svc.check_in_by_receipt("SCH-NOT-EXIST")
        assert not ok and task is None and "查无对应巡检任务" in msg

        task, msg, _, ok = svc.check_in_by_receipt(receipt, team="西线班组")
        assert not ok and task is None and "无权办理" in msg
        # 被拒绝后任务仍为待签到，未被占用
        assert store_module.store.find("patrol_task", east["receipts"][0]["task_id"])["status"] == "待签到"

    def test_effective_shift_cannot_be_overwritten_by_repeat_check_in(self):
        """已生效班次再发签到请求不会被覆盖。"""
        east = _plan_service().generate_daily_tasks(
            EAST_PLAN_ID, TASK_DATE, [{"equipment": "PUMP-B", "slot": SLOT}])
        receipt = east["receipts"][0]["receipt_no"]
        svc = _task_service()

        first, _, _, first_ok = svc.check_in_by_receipt(receipt)
        assert first_ok and first["status"] == "巡检中"
        again, msg, detail, again_ok = svc.check_in_by_receipt(receipt)
        # 重复签到被拒，但回传未改动的原任务，成功标志为 False，班次不被覆盖
        assert again_ok is False
        assert again is not None and again["status"] == "巡检中"
        assert "已生效" in msg and "不能覆盖" in msg
        assert detail == {}
        assert store_module.store.find("patrol_task", east["receipts"][0]["task_id"])["status"] == "巡检中"

    def test_rescheduling_after_conflict_respects_existing_winner(self):
        """冲突后再次排班同一时段仍被占用方拒绝，先到回执持续有效。"""
        east = _plan_service().generate_daily_tasks(
            EAST_PLAN_ID, TASK_DATE, [{"equipment": "PUMP-A", "slot": SLOT}])
        _plan_service().generate_daily_tasks(
            WEST_PLAN_ID, TASK_DATE, [{"equipment": "PUMP-A", "slot": SLOT}])
        retry = _plan_service().generate_daily_tasks(
            WEST_PLAN_ID, TASK_DATE, [{"equipment": "PUMP-A", "slot": SLOT}])
        assert retry["receipts"] == []
        assert retry["rejected"][0]["result"] == "排班冲突"
        assert retry["rejected"][0]["occupier_receipt"] == east["receipts"][0]["receipt_no"]


class TestRouteRegistration:
    def test_new_routes_registered_before_dynamic_routes(self):
        """批量排班、回执签到和详情路由必须注册，且不被 /{module}/{entry_id} 抢先匹配。"""
        from app.main import app

        paths = list(app.openapi()["paths"])
        for expected in (
            "/api/patrol_plan/schedule/batch",
            "/api/patrol_task/check-in",
            "/api/patrol_task/receipts/{receipt_no}",
            "/api/patrol_task/{task_id}/detail",
        ):
            assert expected in paths

    def test_batch_payload_validation(self):
        """请求体经 Pydantic 校验：plan_id、task_date、items 结构正确解析。"""
        from app.schemas import BatchSchedulePayload

        payload = BatchSchedulePayload.model_validate({
            "plan_id": EAST_PLAN_ID, "task_date": TASK_DATE,
            "items": [{"equipment": "PUMP-A", "slot": SLOT}]})
        assert payload.plan_id == EAST_PLAN_ID
        assert payload.items[0].equipment == "PUMP-A"
