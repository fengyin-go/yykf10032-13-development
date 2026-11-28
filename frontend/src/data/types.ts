/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  detail?: ScheduleDetail | null
}

export type ScheduleItemInput = {
  equipment: string
  slot: string
}

export type ReceiptResult = {
  receipt_no: string
  task_id: number
  plan_id: number
  plan_ref: string
  equipment: string
  task_date: string
  slot: string
  team: string
  result: string
  inspection_kind: string
  supervisor_confirmation: string
}

export type RejectedSchedule = {
  equipment: string
  slot: string
  result: string
  reason: string
  task_id?: number
  occupier_task_id?: number
  occupier_receipt?: string
}

export type BatchScheduleResult = {
  ok: boolean
  message: string
  plan_id: number
  task_date: string
  plan_status?: string
  batch_no?: string
  receipts: ReceiptResult[]
  rejected: RejectedSchedule[]
}

export type RemainingDevice = {
  task_id: number
  receipt_no: string
  equipment: string
  slot: string
  status: string
}

export type ScheduleDetail = {
  task_id: number
  receipt_no: string
  plan_ref: string
  plan_id?: number
  equipment: string
  task_date: string
  slot: string
  team: string
  status: string
  schedule_result: string
  inspection_kind: string
  supervisor_confirmation: string
  checkin_allowed: boolean
  conflict_slot?: string
  occupier?: {
    task_id: number
    receipt_no: string
    plan_ref: string
    team: string
    slot: string
  } | null
  batch_remaining?: RemainingDevice[]
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
