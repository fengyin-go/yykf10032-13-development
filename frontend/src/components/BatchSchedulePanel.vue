<template>
  <section class="schedule-panel" data-testid="batch-schedule-panel">
    <header class="panel-head">
      <div>
        <h3>批量生成日任务</h3>
        <p class="page-desc">
          多选设备和排班时段，仅「已确认」计划可生成可签到日任务；同设备同时段最多一张可签到任务，
          被占用的设备会登记为排班冲突，不影响同批其他设备。
        </p>
      </div>
      <button class="btn primary" data-testid="open-batch-schedule" type="button" @click="openModal">
        批量排班
      </button>
    </header>

    <div v-if="lastResult" class="schedule-result" data-testid="schedule-result">
      <p class="result-message">{{ lastResult.message }}</p>
      <table v-if="lastResult.receipts.length" class="data-table">
        <thead>
          <tr>
            <th>排程回执</th>
            <th>设备</th>
            <th>任务日期</th>
            <th>排班时段</th>
            <th>负责班组</th>
            <th>巡检资格</th>
            <th>主管确认</th>
            <th>结果</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="receipt in lastResult.receipts" :key="receipt.receipt_no" :data-testid="`receipt-${receipt.equipment}`">
            <td>{{ receipt.receipt_no }}</td>
            <td>{{ receipt.equipment }}</td>
            <td>{{ receipt.task_date }}</td>
            <td>{{ receipt.slot }}</td>
            <td>{{ receipt.team }}</td>
            <td>{{ receipt.inspection_kind }}</td>
            <td>{{ receipt.supervisor_confirmation || '—' }}</td>
            <td><span class="tag tag-ok">{{ receipt.result }}</span></td>
          </tr>
        </tbody>
      </table>
      <table v-if="lastResult.rejected.length" class="data-table conflict-table">
        <thead>
          <tr>
            <th>设备</th>
            <th>排班时段</th>
            <th>结果</th>
            <th>原因</th>
            <th>占用回执</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in lastResult.rejected" :key="`${item.equipment}-${item.slot}`" :data-testid="`rejected-${item.equipment}`">
            <td>{{ item.equipment }}</td>
            <td>{{ item.slot }}</td>
            <td><span class="tag tag-conflict">{{ item.result }}</span></td>
            <td>{{ item.reason }}</td>
            <td>{{ item.occupier_receipt || '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="showModal" class="modal-backdrop" data-testid="batch-modal">
      <form class="modal" @submit.prevent="submit">
        <h3>批量排班</h3>
        <label class="create-field">
          <span>巡检计划（仅已确认计划可选）</span>
          <select v-model="planId" data-testid="schedule-plan" required>
            <option value="" disabled>请选择已确认计划</option>
            <option v-for="plan in confirmedPlans" :key="String(plan.id)" :value="Number(plan.id)">
              PLAN-{{ String(plan.id).padStart(3, '0') }}｜{{ plan['巡检区域'] }}｜{{ plan['负责班组'] }}｜{{ plan['巡检类别'] }}
            </option>
          </select>
        </label>
        <label class="create-field">
          <span>任务日期</span>
          <input v-model="taskDate" data-testid="schedule-date" type="date" required />
        </label>

        <div class="slot-toolbar">
          <span class="toolbar-label">排班设备（多选）与时段</span>
          <button class="btn" type="button" data-testid="add-schedule-row" @click="addRow">添加设备</button>
        </div>
        <div v-for="(row, index) in rows" :key="index" class="slot-row" :data-testid="`slot-row-${index}`">
          <select v-model="row.equipment" data-testid="slot-equipment" required>
            <option value="" disabled>选择设备</option>
            <option v-for="eq in equipmentOptions" :key="String(eq.id)" :value="eq['设备编号']">
              {{ eq['设备编号'] }}｜{{ eq['设备名称'] }}
            </option>
          </select>
          <input
            v-model="row.slot"
            data-testid="slot-time"
            placeholder="时段 如 08:00-10:00"
            required
          />
          <button class="btn ghost" type="button" @click="removeRow(index)">移除</button>
        </div>

        <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showModal = false">取消</button>
          <button class="btn primary" data-testid="submit-batch" type="submit" :disabled="submitting">
            {{ submitting ? '排班中…' : '生成日任务' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { batchSchedule, listEntries, listEquipment } from '@/api/backend-service'
import type { BatchScheduleResult, EntryRow, ScheduleItemInput } from '@/data/types'

const emit = defineEmits<{ (event: 'scheduled'): void }>()

const confirmedPlans = ref<EntryRow[]>([])
const equipmentOptions = ref<EntryRow[]>([])
const showModal = ref(false)
const submitting = ref(false)
const errorMessage = ref('')
const lastResult = ref<BatchScheduleResult | null>(null)
const planId = ref('')
const taskDate = ref('')
const rows = ref<ScheduleItemInput[]>([{ equipment: '', slot: '08:00-10:00' }])

onMounted(async () => {
  try {
    const [plans, equipment] = await Promise.all([
      listEntries('patrol_plan', { status: '已确认' }),
      listEquipment(),
    ])
    confirmedPlans.value = plans.items
    equipmentOptions.value = equipment.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '基础数据加载失败'
  }
})

function openModal() {
  errorMessage.value = ''
  showModal.value = true
}

function addRow() {
  rows.value.push({ equipment: '', slot: '08:00-10:00' })
}

function removeRow(index: number) {
  if (rows.value.length > 1) rows.value.splice(index, 1)
}

async function submit() {
  errorMessage.value = ''
  const items = rows.value
    .map((row) => ({ equipment: row.equipment.trim(), slot: row.slot.trim() }))
    .filter((row) => row.equipment && row.slot)
  if (!planId.value || !taskDate.value || items.length === 0) {
    errorMessage.value = '请选择计划、任务日期并至少填写一台设备的排班时段'
    return
  }
  submitting.value = true
  try {
    lastResult.value = await batchSchedule(Number(planId.value), taskDate.value, items)
    showModal.value = false
    emit('scheduled')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量排班失败'
  } finally {
    submitting.value = false
  }
}
</script>
