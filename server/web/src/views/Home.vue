<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api/client'
import type { StatsOverview } from '../api/types'

const router = useRouter()
const loading = ref(false)
const stats = ref<StatsOverview | null>(null)

const STATUS_META: Record<string, { label: string; type: 'default' | 'info' | 'success' | 'warning' | 'error' }> = {
  queued: { label: '排队中', type: 'warning' },
  processing: { label: '生成中', type: 'info' },
  done: { label: '已完成', type: 'success' },
  failed: { label: '失败', type: 'error' },
  cancelled: { label: '已取消', type: 'default' },
}

const byStatus = computed(() => stats.value?.jobs.by_status ?? {})
const running = computed(() => (byStatus.value.queued ?? 0) + (byStatus.value.processing ?? 0))

const cards = computed(() => [
  { icon: '📝', label: '生成任务', value: stats.value?.jobs.total ?? 0, desc: `已完成 ${byStatus.value.done ?? 0} · 进行中 ${running.value}`, to: 'dashboard' },
  { icon: '📚', label: '导出文章', value: stats.value?.articles.exported ?? 0, desc: 'data/articles/ 已落盘', to: 'articles' },
  { icon: '🔥', label: '今日热点', value: stats.value?.trending.today ?? 0, desc: '今日已采集条目', to: 'trending' },
  { icon: '🖼', label: '图片库', value: stats.value?.images.total ?? 0, desc: '上传/抓取的可用配图', to: 'images' },
  { icon: '🎬', label: 'AI 媒体', value: stats.value?.ai_media.total ?? 0, desc: 'AI 生图 / 生视频', to: 'ai-media' },
  { icon: '🎨', label: '风格规则', value: stats.value?.style.rules_enabled ?? 0, desc: `启用中 / 共 ${stats.value?.style.rules_total ?? 0} 条 · 语料 ${stats.value?.style.corpus ?? 0}`, to: 'style' },
])

function fmtTime(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

async function load() {
  loading.value = true
  try {
    stats.value = await api.get<StatsOverview>('/api/v1/stats/overview')
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div style="max-width: 1200px; margin: 0 auto">
    <div style="display: flex; align-items: center; gap: 12px; margin-bottom: 16px">
      <h2 style="margin: 0; font-size: 18px">👋 一眼看板</h2>
      <div style="flex: 1" />
      <n-button size="small" @click="router.push({ name: 'trending' })">采集热点</n-button>
      <n-button size="small" @click="router.push({ name: 'style' })">风格工场</n-button>
      <n-button type="primary" size="small" @click="router.push({ name: 'dashboard' })">新建任务</n-button>
    </div>

    <n-spin :show="loading">
      <n-grid :cols="6" :x-gap="12" :y-gap="12" responsive="screen" item-responsive>
        <n-gi v-for="c in cards" :key="c.label" span="6 s:2 m:2">
          <n-card size="small" hoverable style="cursor: pointer" @click="router.push({ name: c.to })">
            <div style="display: flex; align-items: center; gap: 10px">
              <span style="font-size: 24px">{{ c.icon }}</span>
              <div>
                <div style="font-size: 22px; font-weight: 700; line-height: 1.2">{{ c.value }}</div>
                <div style="font-size: 13px; font-weight: 600">{{ c.label }}</div>
              </div>
            </div>
            <n-text depth="3" style="font-size: 12px">{{ c.desc }}</n-text>
          </n-card>
        </n-gi>
      </n-grid>

      <n-card size="small" title="最近任务" style="margin-top: 16px">
        <n-empty v-if="!(stats?.jobs.recent.length)" description="还没有任务，去任务台新建一个吧" style="margin: 12px 0" />
        <div v-else style="display: flex; flex-direction: column">
          <div
            v-for="job in stats?.jobs.recent" :key="job.id"
            class="recent-row"
            @click="router.push(`/jobs/${job.id}`)"
          >
            <span style="color: #818cf8; font-weight: 600">#{{ job.id }}</span>
            <span class="recent-url">{{ job.url }}</span>
            <n-tag :type="STATUS_META[job.status]?.type ?? 'default'" size="tiny" :bordered="false">
              {{ STATUS_META[job.status]?.label ?? job.status }}
            </n-tag>
            <n-text depth="3" style="font-size: 12px">{{ fmtTime(job.created_at) }}</n-text>
          </div>
        </div>
      </n-card>
    </n-spin>
  </div>
</template>

<style scoped>
.recent-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 9px 4px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.06);
  cursor: pointer;
  font-size: 13px;
}
.recent-row:last-child {
  border-bottom: none;
}
.recent-row:hover {
  background: rgba(255, 255, 255, 0.03);
}
.recent-url {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: rgba(255, 255, 255, 0.82);
}
</style>
