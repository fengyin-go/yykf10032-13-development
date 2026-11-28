<template>
  <div v-if="detail" class="modal-backdrop" data-testid="task-detail-modal" @click.self="$emit('close')">
    <section class="modal detail-modal">
      <header class="detail-head">
        <h3>巡检任务详情 · 任务单 {{ detail.task_id }}</h3>
        <button class="btn ghost" type="button" data-testid="close-detail" @click="$emit('close')">关闭</button>
      </header>

      <dl class="detail-grid">
        <dt>排程回执</dt><dd>{{ detail.receipt_no || '无（未取得可签到回执）' }}</dd>
        <dt>关联计划</dt><dd>{{ detail.plan_ref }}</dd>
        <dt>巡检设备</dt><dd>{{ detail.equipment }}</dd>
        <dt>任务日期</dt><dd>{{ detail.task_date }}</dd>
        <dt>排班时段</dt><dd>{{ detail.slot }}</dd>
        <dt>负责班组</dt><dd>{{ detail.team }}</dd>
        <dt>当前状态</dt><dd>
          <span :class="['tag', detail.status === '排班冲突' ? 'tag-conflict' : 'tag-ok']">{{ detail.status }}</span>
        </dd>
        <dt>巡检资格</dt><dd>{{ detail.inspection_kind || '—' }}</dd>
        <dt>主管确认</dt><dd>{{ detail.supervisor_confirmation || '—' }}</dd>
        <dt>可否签到</dt><dd>{{ detail.checkin_allowed ? '可签到' : '不可签到' }}</dd>
      </dl>

      <div v-if="detail.status === '排班冲突'" class="conflict-box" data-testid="conflict-box">
        <h4>排班冲突信息</h4>
        <p>
          冲突时段：<strong>{{ detail.conflict_slot }}</strong>
        </p>
        <p v-if="detail.occupier">
          占用班次：任务单 {{ detail.occupier.task_id }}，回执 {{ detail.occupier.receipt_no || '无' }}，
          归属班组 {{ detail.occupier.team }}（{{ detail.occupier.plan_ref }}）
        </p>
        <p class="conflict-tip">同设备同时段仅允许一张可签到任务，本任务不能进入巡检中。</p>

        <h4>这批还剩这些设备可以巡</h4>
        <table v-if="detail.batch_remaining && detail.batch_remaining.length" class="data-table">
          <thead>
            <tr>
              <th>任务单</th>
              <th>设备</th>
              <th>时段</th>
              <th>排程回执</th>
              <th>当前状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in detail.batch_remaining" :key="item.task_id" :data-testid="`remaining-${item.equipment}`">
              <td>{{ item.task_id }}</td>
              <td>{{ item.equipment }}</td>
              <td>{{ item.slot }}</td>
              <td>{{ item.receipt_no || '—' }}</td>
              <td>{{ item.status }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="conflict-tip">本批没有其他可巡设备。</p>
      </div>

      <div v-else-if="detail.batch_remaining && detail.batch_remaining.length" class="conflict-box">
        <h4>同批其他可巡设备</h4>
        <ul class="remaining-list">
          <li v-for="item in detail.batch_remaining" :key="item.task_id">
            {{ item.equipment }}（{{ item.slot }}，回执 {{ item.receipt_no }}，{{ item.status }}）
          </li>
        </ul>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import type { ScheduleDetail } from '@/data/types'

defineProps<{ detail: ScheduleDetail | null }>()
defineEmits<{ (event: 'close'): void }>()
</script>
