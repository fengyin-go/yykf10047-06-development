import { fetchJson, request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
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

async function coveragePost<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(`/api/coverage${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const payload = await response.json()
  if (!response.ok) throw new Error(payload.detail ?? '操作未成功')
  return payload as T
}

export type CoverageGap = { start: string; end: string; minutes: number }
export type AdoptedLog = {
  log_id: number
  raw_start: string
  raw_end: string
  clipped_start: string
  clipped_end: string
  posted_at: string | null
  status: string
}
export type CoverageSnapshot = {
  evaluable: boolean
  reason: string | null
  criteria_version: string
  criteria_text: string
  window: { start: string; end: string } | null
  adopted_logs: AdoptedLog[]
  covered_intervals: CoverageGap[]
  gap_intervals: CoverageGap[]
  window_minutes: number
  covered_minutes: number
  missing_minutes: number
  verdict: string
  adopted_log_rows?: EntryRow[]
}
export type CoverageEvent = {
  event_id: number
  event_type: string
  actor: string
  note: string | null
  created_at: string
  payload: Record<string, unknown>
}
export type FeedbackView = {
  feedback_id: string
  request_id: string | null
  sample_id: number
  sample_code: string | null
  opened_at: string
  signed: boolean
  signed_at: string | null
  events: CoverageEvent[]
  snapshot: CoverageSnapshot
  reused_request?: boolean
}
export type TaskView = {
  task_id: string
  sample_id: number
  feedback_id: string | null
  basis: string
  dispatched_at: string
  status: string
  evidence_log_ids: number[]
  receipt: {
    basis_label: string
    gap_start_hint: string
    dispatched_gaps: CoverageGap[]
    adopted_logs: AdoptedLog[]
    window: { start: string; end: string }
    criteria_version: string
    note: string | null
  }
  events: CoverageEvent[]
}
export type ChecklistItem = {
  sample_id: number
  sample_code: string | null
  sample_status: string
  window: { start: string; end: string } | null
  coverage: {
    verdict: string
    covered_minutes: number
    missing_minutes: number
    window_minutes: number
    gap_intervals: CoverageGap[]
    covered_intervals: CoverageGap[]
    criteria_version: string
  } | null
  latest_feedback: {
    feedback_id: string
    opened_at: string
    signed: boolean
    signed_at: string | null
    verdict_at_open: string
    gaps_at_open: CoverageGap[]
  } | null
  open_tasks: number
  tasks: { task_id: string; status: string; basis: string; dispatched_at: string; gap_start_hint: string }[]
}

export async function loadChecklist(): Promise<ChecklistItem[]> {
  return fetchJson<{ ok: boolean; items: ChecklistItem[] }>('/api/coverage/checklist').then((r) => r.items)
}

export async function loadEvaluation(sampleId: number): Promise<CoverageSnapshot> {
  return fetchJson<{ ok: boolean; data: CoverageSnapshot }>(
    `/api/coverage/samples/${sampleId}/evaluation`,
  ).then((r) => r.data)
}

export async function openFeedback(
  sampleId: number,
  actor: string,
  requestId: string,
  note = '',
): Promise<{ data: FeedbackView }> {
  return coveragePost('/feedback', {
    sample_id: sampleId,
    actor,
    request_id: requestId || null,
    note: note || null,
  })
}

export async function signFeedback(feedbackId: string, actor: string): Promise<{ data: FeedbackView }> {
  return coveragePost(`/feedback/${feedbackId}/sign`, { actor })
}

export async function loadFeedback(sampleId?: number): Promise<FeedbackView[]> {
  const query = sampleId ? `?sample_id=${sampleId}` : ''
  return fetchJson<{ ok: boolean; items: FeedbackView[] }>(`/api/coverage/feedback${query}`).then(
    (r) => r.items,
  )
}

export async function dispatchTask(input: {
  sampleId: number
  actor: string
  basis: 'current' | 'feedback'
  feedbackId?: string | null
  note?: string
}): Promise<{ data: TaskView }> {
  return coveragePost('/tasks', {
    sample_id: input.sampleId,
    actor: input.actor,
    basis: input.basis,
    feedback_id: input.feedbackId ?? null,
    note: input.note ?? null,
  })
}

export async function loadTasks(sampleId?: number): Promise<TaskView[]> {
  const query = sampleId ? `?sample_id=${sampleId}` : ''
  return fetchJson<{ ok: boolean; items: TaskView[] }>(`/api/coverage/tasks${query}`).then((r) => r.items)
}

export async function submitTaskEvidence(
  taskId: string,
  logIds: number[],
  actor: string,
): Promise<{ data: TaskView }> {
  return coveragePost(`/tasks/${taskId}/evidence`, { log_ids: logIds, actor })
}

export async function confirmTask(taskId: string, actor: string): Promise<{ data: TaskView }> {
  return coveragePost(`/tasks/${taskId}/confirm`, { actor })
}
