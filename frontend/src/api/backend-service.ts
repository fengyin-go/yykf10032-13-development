import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  BatchScheduleResult,
  EntryRow,
  OverviewResult,
  PageResult,
  ScheduleDetail,
  ScheduleItemInput,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ======== 巡检计划批量排班与排程回执 ========

export async function batchSchedule(
  planId: number,
  taskDate: string,
  items: ScheduleItemInput[],
): Promise<BatchScheduleResult> {
  const response = await request('/api/patrol_plan/schedule/batch', {
    method: 'POST',
    body: JSON.stringify({ plan_id: planId, task_date: taskDate, items }),
  })
  if (!response.ok) throw new Error('批量排班请求失败')
  return await response.json()
}

export async function checkInByReceipt(
  receiptNo: string,
  team?: string,
): Promise<ActionResult> {
  const response = await request('/api/patrol_task/check-in', {
    method: 'POST',
    body: JSON.stringify({ receipt_no: receiptNo, team: team || null }),
  })
  if (!response.ok) throw new Error('签到请求失败')
  return await response.json()
}

export async function loadTaskDetail(taskId: number): Promise<ScheduleDetail> {
  const response = await request(`/api/patrol_task/${taskId}/detail`)
  if (!response.ok) throw new Error('巡检任务详情读取失败')
  return await response.json()
}

export async function loadReceiptDetail(receiptNo: string): Promise<ScheduleDetail> {
  const response = await request(`/api/patrol_task/receipts/${encodeURIComponent(receiptNo)}`)
  if (!response.ok) throw new Error('排程回执详情读取失败')
  return await response.json()
}

export async function listEquipment(): Promise<PageResult> {
  const response = await request('/api/equipment?size=200')
  if (!response.ok) throw new Error('设备台账读取失败')
  return await response.json()
}
