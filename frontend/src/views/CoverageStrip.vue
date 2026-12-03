<template>
  <div v-if="item.coverage && item.window" class="strip">
    <div class="strip-scale">
      <span>{{ item.window.start }}</span>
      <span>{{ item.window.end }}</span>
    </div>
    <div class="strip-track" :data-testid="`strip-${item.sample_id}`">
      <div
        v-for="(seg, index) in segments"
        :key="seg.kind + index"
        :class="['strip-seg', seg.kind]"
        :style="{ left: seg.left + '%', width: seg.width + '%' }"
        :title="`${seg.start}-${seg.end} ${seg.minutes} 分钟`"
      >
        {{ seg.start }}-{{ seg.end }}
      </div>
    </div>
    <div class="strip-legend">
      <span><i class="dot covered" />已覆盖</span>
      <span><i class="dot gap" />缺段（不得作为通过依据）</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

import type { ChecklistItem } from '@/api/backend-service'

const props = defineProps<{ item: ChecklistItem }>()

function toMinutes(text: string): number {
  const [hour, minute] = text.split(':').map(Number)
  return hour * 60 + minute
}

type Segment = {
  kind: 'covered' | 'gap'
  start: string
  end: string
  minutes: number
  left: number
  width: number
}

const segments = computed<Segment[]>(() => {
  const coverage = props.item.coverage
  const window = props.item.window
  if (!coverage || !window) return []
  const windowStart = toMinutes(window.start)
  const span = Math.max(1, coverage.window_minutes)
  const build = (
    rows: { start: string; end: string; minutes: number }[],
    kind: 'covered' | 'gap',
  ): Segment[] =>
    rows.map((row) => {
      const startMinute = toMinutes(row.start)
      const endMinute = toMinutes(row.end)
      return {
        kind,
        start: row.start,
        end: row.end,
        minutes: row.minutes,
        left: ((startMinute - windowStart) / span) * 100,
        width: ((endMinute - startMinute) / span) * 100,
      }
    })
  return [
    ...build(coverage.covered_intervals, 'covered'),
    ...build(coverage.gap_intervals, 'gap'),
  ].sort((a, b) => a.left - b.left)
})
</script>

<style scoped>
.strip {
  margin: 6px 0;
}
.strip-scale {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: var(--muted);
}
.strip-track {
  position: relative;
  height: 30px;
  background: #f1f5f9;
  border-radius: 6px;
  overflow: hidden;
  margin: 2px 0;
}
.strip-seg {
  position: absolute;
  top: 0;
  height: 100%;
  font-size: 11px;
  line-height: 30px;
  color: #fff;
  text-align: center;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 2px;
}
.strip-seg.covered {
  background: #22c55e;
}
.strip-seg.gap {
  background: #ef4444;
}
.strip-legend {
  display: flex;
  gap: 14px;
  font-size: 12px;
  color: var(--muted);
}
.dot {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  margin-right: 4px;
}
.dot.covered {
  background: #22c55e;
}
.dot.gap {
  background: #ef4444;
}
</style>
