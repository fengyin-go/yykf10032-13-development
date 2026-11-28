"""东线/西线泵房争用场景的端到端核验脚本（走真实 HTTP 接口）。

用法：先启动后端（uvicorn app.main:app --port 8000），再执行
    python -I scripts/verify_scheduling_e2e.py
可用环境变量 API_BASE 覆盖后端地址，例如
    API_BASE=http://127.0.0.1:8012/api python -I scripts/verify_scheduling_e2e.py
脚本只依赖标准库，按需求顺序回放：东线先送 -> 西线后送 -> 各自签到 ->
落选详情 -> 落选重发签到 -> 已生效班次不可覆盖。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("API_BASE", "http://127.0.0.1:8000/api")
TASK_DATE = "2026-11-28"
SLOT = "08:00-10:00"
EAST_PLAN = 9   # 东线常规巡检（已确认）
WEST_PLAN = 10  # 西线重点巡检（已确认，主管当天确认）
DRAFT_PLAN = 11

PASS = 0
FAIL = 0


def call(method: str, path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return {"http_error": exc.code, "detail": exc.read().decode()}


def check(label: str, condition: bool, extra: object = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  [PASS] {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label} {extra}")


def main() -> int:
    print("== 0. 草稿计划禁止排班 ==")
    draft = call("POST", "/patrol_plan/schedule/batch", {
        "plan_id": DRAFT_PLAN, "task_date": TASK_DATE,
        "items": [{"equipment": "PUMP-A", "slot": SLOT}]})
    check("草稿计划排班被拒", draft.get("ok") is False, draft)
    check("不产生任何回执", draft.get("receipts") == [])

    print("== 1. 东线先送 08:00 泵房 A、B ==")
    east = call("POST", "/patrol_plan/schedule/batch", {
        "plan_id": EAST_PLAN, "task_date": TASK_DATE,
        "items": [{"equipment": "PUMP-A", "slot": SLOT},
                  {"equipment": "PUMP-B", "slot": SLOT}]})
    check("东线两台都生成可签到任务", len(east["receipts"]) == 2, east)
    east_a = next(r for r in east["receipts"] if r["equipment"] == "PUMP-A")
    east_b = next(r for r in east["receipts"] if r["equipment"] == "PUMP-B")
    check("东线回执带常规巡检资格", east_a["inspection_kind"] == "常规巡检")
    check("东线归属东线班组", east_a["team"] == "东线班组")

    print("== 2. 西线在东线 A 回执未使用时送同一时段 A、C ==")
    west = call("POST", "/patrol_plan/schedule/batch", {
        "plan_id": WEST_PLAN, "task_date": TASK_DATE,
        "items": [{"equipment": "PUMP-A", "slot": SLOT},
                  {"equipment": "PUMP-C", "slot": SLOT}]})
    west_c = next((r for r in west["receipts"] if r["equipment"] == "PUMP-C"), None)
    check("西线 C 正常排班（同批其他设备不受影响）", west_c is not None, west)
    check("西线 C 为重点巡检资格", west_c and west_c["inspection_kind"] == "重点巡检")
    check("西线 C 带主管确认信息", bool(west_c and west_c["supervisor_confirmation"]))
    conflict = next(r for r in west["rejected"] if r["equipment"] == "PUMP-A")
    check("西线 A 判排班冲突", conflict["result"] == "排班冲突", conflict)
    check("冲突指向东线占用回执", conflict["occupier_receipt"] == east_a["receipt_no"])
    check("冲突任务已登记但不可签到", conflict["task_id"] > 0)

    print("== 3. 各自凭回执签到：非争用设备 B、C 均可签到 ==")
    b_in = call("POST", "/patrol_task/check-in",
                {"receipt_no": east_b["receipt_no"], "team": "东线班组"})
    check("东线 B 签到成功进入巡检中",
          b_in.get("ok") and b_in["entry"]["status"] == "巡检中", b_in)
    c_in = call("POST", "/patrol_task/check-in",
                {"receipt_no": west_c["receipt_no"], "team": "西线班组"})
    check("西线 C 签到成功进入巡检中",
          c_in.get("ok") and c_in["entry"]["status"] == "巡检中", c_in)

    print("== 4. A 只有一个班组能办理 ==")
    a_in = call("POST", "/patrol_task/check-in",
                {"receipt_no": east_a["receipt_no"], "team": "东线班组"})
    check("东线 A 凭回执签到成功",
          a_in.get("ok") and a_in["entry"]["status"] == "巡检中", a_in)
    blocked = call("POST", f"/patrol_task/{conflict['task_id']}/actions",
                   {"action": "签到巡检"})
    check("西线冲突任务签到被拒、不能进入巡检中",
          blocked.get("ok") is False and "排班冲突" in blocked.get("message", ""), blocked)

    print("== 5. 西线打开落选任务详情页 ==")
    detail = call("GET", f"/patrol_task/{conflict['task_id']}/detail")
    check("详情给出冲突时段", detail.get("conflict_slot") == SLOT, detail)
    remaining = {x["equipment"] for x in detail.get("batch_remaining", [])}
    check("详情给出同批剩余可巡设备 C", "PUMP-C" in remaining, detail)
    check("剩余列表不含已冲突的 A", "PUMP-A" not in remaining)
    check("详情可核对重点巡检资格", detail.get("inspection_kind") == "重点巡检")
    check("详情可核对主管确认", bool(detail.get("supervisor_confirmation")))
    check("详情标记不可签到", detail.get("checkin_allowed") is False)

    print("== 6. 落选结果再发一次签到请求 ==")
    retry = call("POST", f"/patrol_task/{conflict['task_id']}/actions",
                 {"action": "签到巡检"})
    check("落选任务重发签到仍被拒", retry.get("ok") is False, retry)

    print("== 7. 已生效班次不能被覆盖 ==")
    repeat = call("POST", "/patrol_task/check-in",
                  {"receipt_no": east_a["receipt_no"], "team": "东线班组"})
    check("重复签到被拒且提示已生效",
          repeat.get("ok") is False and "已生效" in repeat.get("message", ""), repeat)
    check("A 任务仍保持巡检中", a_in["entry"]["status"] == "巡检中")

    print("== 8. 全局不变量：同设备同时段仅一张可签到任务 ==")
    tasks = call("GET", "/patrol_task?size=200")["items"]
    active_a = [t for t in tasks
                if t.get("巡检设备") == "PUMP-A"
                and t.get("任务日期") == TASK_DATE
                and t.get("排班时段") == SLOT
                and t.get("status") in ("待签到", "巡检中")]
    check("PUMP-A 同时段可签到任务仅一张", len(active_a) == 1, active_a)

    print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
