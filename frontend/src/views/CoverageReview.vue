<template>
  <section class="page coverage-page">
    <header class="page-head">
      <div>
        <h2>温控覆盖复核</h2>
        <p class="page-desc">
          按样本入库至移出的实际保存区间判定温控覆盖，交叠日志不重复计时；缺段显式列出且不得作为通过依据。
          反馈快照只增不改，补日志事项按口径派发并凭补证完成、另办确认。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="coverage-refresh" @click="reload">刷新复核数据</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>
    <p v-else-if="noticeMessage" class="notice-text">{{ noticeMessage }}</p>

    <div class="coverage-layout">
      <!-- 左：样本复核清单 -->
      <div class="checklist-panel">
        <h3>样本复核清单</h3>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>样本</th>
                <th>保存区间</th>
                <th>覆盖结论</th>
                <th>覆盖/缺段(分钟)</th>
                <th>缺段</th>
                <th>反馈/事项</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in checklist"
                :key="item.sample_id"
                :class="{ selected: item.sample_id === selectedSampleId }"
                :data-testid="`checklist-row-${item.sample_id}`"
                @click="selectSample(item.sample_id)"
              >
                <td>
                  <button class="link" type="button">{{ item.sample_code ?? item.sample_id }}</button>
                  <div class="sub-text">{{ item.sample_status }}</div>
                </td>
                <td>{{ item.window ? `${item.window.start}-${item.window.end}` : '未设置区间' }}</td>
                <td>
                  <span v-if="item.coverage" :class="['badge', item.coverage.verdict === '通过' ? 'pass' : 'fail']">
                    {{ item.coverage.verdict }}
                  </span>
                  <span v-else class="badge muted">不可判定</span>
                </td>
                <td>
                  <template v-if="item.coverage">
                    {{ item.coverage.covered_minutes }} /
                    <span :class="{ 'error-text': item.coverage.missing_minutes > 0 }">
                      {{ item.coverage.missing_minutes }}
                    </span>
                  </template>
                  —
                </td>
                <td>
                  <div v-if="item.coverage && item.coverage.gap_intervals.length" class="gap-cell">
                    <span v-for="gap in item.coverage.gap_intervals" :key="gap.start" class="gap-tag">
                      {{ gap.start }}-{{ gap.end }}
                    </span>
                  </div>
                  <span v-else class="sub-text">无</span>
                </td>
                <td>
                  <div class="sub-text">反馈：{{ item.latest_feedback ? item.latest_feedback.feedback_id + (item.latest_feedback.signed ? '（已签收）' : '（未签收）') : '无' }}</div>
                  <div class="sub-text">待办事项：{{ item.open_tasks }}</div>
                </td>
              </tr>
              <tr v-if="!checklist.length">
                <td colspan="6" class="empty-state">暂无样本数据</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 右：选中样本的复核详情 -->
      <div v-if="selected" class="detail-panel">
        <h3>{{ selected.sample_code ?? selected.sample_id }} 的复核详情</h3>

        <!-- 当前覆盖判定 -->
        <article class="detail-card">
          <h4>当前覆盖判定（口径 {{ criteriaVersion }}）</h4>
          <div v-if="!selected.coverage" class="sub-text">该样本未设置有效的入库/移出时间，暂不可判定。</div>
          <template v-else>
            <CoverageStrip :item="selected" />
            <div class="kv-grid">
              <div><dt>保存区间</dt><dd>{{ selected.window?.start }} - {{ selected.window?.end }}（{{ selected.coverage.window_minutes }} 分钟）</dd></div>
              <div><dt>覆盖时长</dt><dd>{{ selected.coverage.covered_minutes }} 分钟（交叠已去重）</dd></div>
              <div><dt>缺段时长</dt><dd :class="{ 'error-text': selected.coverage.missing_minutes > 0 }">{{ selected.coverage.missing_minutes }} 分钟</dd></div>
            </div>
            <div class="segment-list">
              <div v-for="seg in selected.coverage.covered_intervals" :key="'c' + seg.start" class="seg covered">
                已覆盖 {{ seg.start }}-{{ seg.end }}（{{ seg.minutes }} 分钟）
              </div>
              <div v-for="seg in selected.coverage.gap_intervals" :key="'g' + seg.start" class="seg gap" data-testid="gap-segment">
                缺段 {{ seg.start }}-{{ seg.end }}（{{ seg.minutes }} 分钟）— 不得作为通过依据
              </div>
            </div>
          </template>
        </article>

        <!-- 缺段反馈 -->
        <article class="detail-card">
          <h4>缺段反馈（快照只增不改）</h4>
          <form class="inline-form" @submit.prevent="handleOpenFeedback">
            <label><span>复核员</span><input v-model="feedbackActor" data-testid="feedback-actor" /></label>
            <label><span>请求号(可空)</span><input v-model="requestId" placeholder="中断后凭此恢复" data-testid="feedback-request" /></label>
            <button class="btn primary" type="submit" data-testid="open-feedback">打开缺段反馈</button>
          </form>
          <table v-if="feedbacks.length" class="data-table inner-table">
            <thead>
              <tr><th>反馈号</th><th>打开时间</th><th>打开时缺段</th><th>口径</th><th>签收</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="fb in feedbacks" :key="fb.feedback_id" :data-testid="`feedback-row-${fb.feedback_id}`">
                <td>{{ fb.feedback_id }}<div class="sub-text">{{ fb.request_id ? '请求 ' + fb.request_id : '' }}</div></td>
                <td>{{ fb.opened_at }}</td>
                <td>
                  <span v-for="gap in fb.snapshot.gap_intervals" :key="gap.start" class="gap-tag">
                    {{ gap.start }}-{{ gap.end }}
                  </span>
                  <span v-if="!fb.snapshot.gap_intervals.length" class="sub-text">无缺段</span>
                </td>
                <td class="sub-text">{{ fb.snapshot.criteria_version }}</td>
                <td>
                  <span :class="['badge', fb.signed ? 'pass' : 'fail']">{{ fb.signed ? '已签收 ' + fb.signed_at : '未签收' }}</span>
                </td>
                <td>
                  <button v-if="!fb.signed" class="link" type="button" :data-testid="`sign-${fb.feedback_id}`" @click="handleSign(fb.feedback_id)">
                    签收
                  </button>
                  <span v-else class="sub-text">不可改写</span>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-else class="sub-text">还没有缺段反馈。</p>
        </article>

        <!-- 补日志事项 -->
        <article class="detail-card">
          <h4>补日志事项（按实际缺段派发）</h4>
          <form class="inline-form" @submit.prevent="handleDispatch">
            <label><span>值班员</span><input v-model="dispatchActor" data-testid="dispatch-actor" /></label>
            <label>
              <span>采用口径</span>
              <select v-model="basis" data-testid="dispatch-basis">
                <option value="current">按当前实际未覆盖时间</option>
                <option value="feedback">按缺段反馈（补录前判断）</option>
              </select>
            </label>
            <label v-if="basis === 'feedback'">
              <span>选择反馈</span>
              <select v-model="dispatchFeedbackId" data-testid="dispatch-feedback">
                <option v-for="fb in feedbacks" :key="fb.feedback_id" :value="fb.feedback_id">
                  {{ fb.feedback_id }}（缺段 {{ fb.snapshot.gap_intervals.map((g) => g.start).join(',') || '无' }}）
                </option>
              </select>
            </label>
            <button class="btn primary" type="submit" data-testid="dispatch-task">派发补日志事项</button>
          </form>

          <div v-for="task in tasks" :key="task.task_id" class="task-card" :data-testid="`task-row-${task.task_id}`">
            <div class="task-head">
              <strong>{{ task.task_id }}</strong>
              <span :class="['badge', taskStatusClass(task.status)]">{{ task.status }}</span>
              <span class="sub-text">派发于 {{ task.dispatched_at }}</span>
            </div>
            <div class="kv-grid">
              <div><dt>口径</dt><dd>{{ task.receipt.basis_label }}</dd></div>
              <div><dt>待补起点</dt><dd class="error-text">{{ task.receipt.gap_start_hint }}</dd></div>
              <div>
                <dt>派发缺段</dt>
                <dd>
                  <span v-for="gap in task.receipt.dispatched_gaps" :key="gap.start" class="gap-tag">
                    {{ gap.start }}-{{ gap.end }}（{{ gap.minutes }}分）
                  </span>
                </dd>
              </div>
              <div>
                <dt>回执采用日志</dt>
                <dd class="sub-text">{{ task.receipt.adopted_logs.map((log) => '#' + log.log_id + ' ' + log.clipped_start + '-' + log.clipped_end).join('；') || '无' }}</dd>
              </div>
            </div>

            <div v-if="task.status === '待补证'" class="evidence-box">
              <div class="sub-text">勾选本次补报的温控日志作为补证（须实际覆盖全部派发缺段）：</div>
              <div v-for="log in evidenceCandidates" :key="Number(log.id)" class="evidence-option">
                <label>
                  <input
                    type="checkbox"
                    :value="Number(log.id)"
                    v-model="evidenceSelection[task.task_id]"
                    :data-testid="`evidence-${task.task_id}-${log.id}`"
                  />
                  #{{ log.id }} {{ log['日志开始'] }}-{{ log['日志结束'] }}（{{ log.status }}，入账 {{ log['入账时间'] ?? '—' }}）
                </label>
              </div>
              <button class="btn" type="button" :data-testid="`submit-evidence-${task.task_id}`" @click="handleEvidence(task)">
                提交补证
              </button>
            </div>
            <button
              v-if="task.status === '已补证'"
              class="btn primary"
              type="button"
              :data-testid="`confirm-${task.task_id}`"
              @click="handleConfirm(task.task_id)"
            >
              全部补齐，另办确认
            </button>

            <details class="event-details">
              <summary>事件回查（{{ task.events.length }}）</summary>
              <ul class="event-list">
                <li v-for="event in task.events" :key="event.event_id">
                  <span class="event-time">{{ event.created_at }}</span>
                  <span class="event-type">{{ event.event_type }}</span>
                  <span class="sub-text">{{ event.actor }}<template v-if="event.note">｜{{ event.note }}</template></span>
                </li>
              </ul>
            </details>
          </div>
          <p v-if="!tasks.length" class="sub-text">还没有补日志事项。</p>
        </article>
      </div>
      <div v-else class="detail-panel empty-detail">请在左侧选择一个样本查看温控覆盖复核详情。</div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  confirmTask,
  dispatchTask,
  listEntries,
  loadChecklist,
  loadFeedback,
  loadTasks,
  openFeedback,
  signFeedback,
  submitTaskEvidence,
  type ChecklistItem,
  type FeedbackView,
  type TaskView,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'
import CoverageStrip from './CoverageStrip.vue'

const checklist = ref<ChecklistItem[]>([])
const selectedSampleId = ref<number | null>(null)
const feedbacks = ref<FeedbackView[]>([])
const tasks = ref<TaskView[]>([])
const tempLogs = ref<EntryRow[]>([])
const errorMessage = ref('')
const noticeMessage = ref('')

const feedbackActor = ref('复核员')
const requestId = ref('')
const dispatchActor = ref('值班员')
const basis = ref<'current' | 'feedback'>('current')
const dispatchFeedbackId = ref('')
const evidenceSelection = reactive<Record<string, number[]>>({})

const selected = computed(() =>
  checklist.value.find((item) => item.sample_id === selectedSampleId.value) ?? null,
)
const criteriaVersion = computed(() =>
  selected.value?.coverage?.criteria_version ?? 'TEMP-COVERAGE-V1',
)
const evidenceCandidates = computed(() =>
  tempLogs.value.filter((log) => log.status !== '已撤回'),
)

function taskStatusClass(status: string): string {
  if (status === '已确认') return 'pass'
  if (status === '已补证') return 'pending'
  if (status === '已撤销') return 'muted'
  return 'fail'
}

function flashNotice(text: string) {
  noticeMessage.value = text
  errorMessage.value = ''
}

function flashError(text: string) {
  errorMessage.value = text
  noticeMessage.value = ''
}

async function selectSample(sampleId: number) {
  selectedSampleId.value = sampleId
  await loadSampleDetails()
}

async function loadSampleDetails() {
  if (selectedSampleId.value === null) return
  const id = selectedSampleId.value
  feedbacks.value = await loadFeedback(id)
  tasks.value = await loadTasks(id)
  for (const task of tasks.value) {
    if (!(task.task_id in evidenceSelection)) evidenceSelection[task.task_id] = []
  }
  if (feedbacks.value.length && !dispatchFeedbackId.value) {
    dispatchFeedbackId.value = feedbacks.value[feedbacks.value.length - 1].feedback_id
  }
}

async function reload() {
  try {
    checklist.value = await loadChecklist()
    tempLogs.value = (await listEntries('temperature')).items
    if (selectedSampleId.value === null && checklist.value.length) {
      await selectSample(checklist.value[0].sample_id)
    } else if (selectedSampleId.value !== null) {
      await loadSampleDetails()
    }
  } catch (error) {
    flashError(error instanceof Error ? error.message : '复核数据读取失败')
  }
}

async function handleOpenFeedback() {
  if (selectedSampleId.value === null) return
  try {
    const result = await openFeedback(selectedSampleId.value, feedbackActor.value, requestId.value.trim())
    flashNotice(
      result.data.reused_request
        ? `已按请求号恢复原反馈 ${result.data.feedback_id}`
        : `已打开反馈 ${result.data.feedback_id} 并固化当前判定快照`,
    )
    requestId.value = ''
    await reload()
  } catch (error) {
    flashError(error instanceof Error ? error.message : '打开反馈失败')
  }
}

async function handleSign(feedbackId: string) {
  try {
    await signFeedback(feedbackId, feedbackActor.value || '复核员')
    flashNotice(`反馈 ${feedbackId} 已签收，正文不可再改写`)
    await reload()
  } catch (error) {
    flashError(error instanceof Error ? error.message : '签收失败')
  }
}

async function handleDispatch() {
  if (selectedSampleId.value === null) return
  try {
    const result = await dispatchTask({
      sampleId: selectedSampleId.value,
      actor: dispatchActor.value,
      basis: basis.value,
      feedbackId: basis.value === 'feedback' ? dispatchFeedbackId.value : null,
    })
    flashNotice(`已派发 ${result.data.task_id}，待补起点 ${result.data.receipt.gap_start_hint}`)
    await reload()
  } catch (error) {
    flashError(error instanceof Error ? error.message : '派发失败')
  }
}

async function handleEvidence(task: TaskView) {
  const logIds = evidenceSelection[task.task_id] ?? []
  if (!logIds.length) {
    flashError('请至少勾选一条补报温控日志')
    return
  }
  try {
    const result = await submitTaskEvidence(task.task_id, logIds, dispatchActor.value || '值班员')
    flashNotice(`事项 ${result.data.task_id} 补证已登记，状态：${result.data.status}`)
    await reload()
  } catch (error) {
    flashError(error instanceof Error ? error.message : '补证失败')
  }
}

async function handleConfirm(taskId: string) {
  try {
    const result = await confirmTask(taskId, dispatchActor.value || '值班员')
    flashNotice(`事项 ${result.data.task_id} 已另办确认`)
    await reload()
  } catch (error) {
    flashError(error instanceof Error ? error.message : '确认失败')
  }
}

onMounted(reload)
</script>

<style scoped>
.coverage-layout {
  display: grid;
  grid-template-columns: minmax(420px, 1.2fr) minmax(380px, 1fr);
  gap: 16px;
  align-items: start;
}
.checklist-panel,
.detail-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
}
.checklist-panel tr.selected {
  background: #eff6ff;
}
.detail-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.empty-detail {
  color: var(--muted);
  font-size: 13px;
}
.detail-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
}
.detail-card h4 {
  margin: 0 0 8px;
  font-size: 14px;
}
.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
}
.badge.pass {
  background: #dcfce7;
  color: #166534;
}
.badge.fail {
  background: #fee2e2;
  color: #991b1b;
}
.badge.pending {
  background: #fef9c3;
  color: #854d0e;
}
.badge.muted {
  background: #f1f5f9;
  color: #64748b;
}
.gap-tag {
  display: inline-block;
  background: #fee2e2;
  color: #991b1b;
  border-radius: 4px;
  padding: 1px 6px;
  margin: 1px 2px 1px 0;
  font-size: 12px;
}
.sub-text {
  color: var(--muted);
  font-size: 12px;
}
.gap-cell {
  display: flex;
  flex-wrap: wrap;
}
.kv-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 6px 12px;
  margin: 8px 0;
}
.kv-grid dt {
  font-size: 12px;
  color: var(--muted);
}
.kv-grid dd {
  margin: 2px 0 0;
  font-size: 13px;
}
.segment-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.seg {
  font-size: 12px;
  padding: 4px 8px;
  border-radius: 4px;
}
.seg.covered {
  background: #dcfce7;
  color: #166534;
}
.seg.gap {
  background: #fee2e2;
  color: #991b1b;
}
.inline-form {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: flex-end;
  margin-bottom: 10px;
}
.inline-form label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.inline-form input,
.inline-form select {
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13px;
}
.inner-table {
  margin-top: 6px;
}
.task-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 10px;
  background: #fafbfc;
}
.task-head {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 6px;
}
.evidence-box {
  margin: 8px 0;
  padding: 8px;
  background: #fff;
  border: 1px dashed var(--border);
  border-radius: 6px;
}
.evidence-option {
  font-size: 13px;
  margin: 4px 0;
}
.event-details {
  margin-top: 8px;
}
.event-list {
  margin: 6px 0 0;
  padding-left: 18px;
  font-size: 12px;
}
.event-list li {
  margin-bottom: 4px;
}
.event-time {
  color: var(--muted);
  margin-right: 6px;
}
.event-type {
  font-weight: 600;
  margin-right: 6px;
}
.notice-text {
  color: #166534;
  font-size: 13px;
}
</style>
