<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useMessage } from 'naive-ui'
import { api } from '../api/client'
import type { TrendingItemData, TrendingSourceDef } from '../api/types'

const router = useRouter()
const message = useMessage()

const sources = ref<TrendingSourceDef[]>([])
const states = ref<Record<string, CollectState>>({})
const activeSource = ref<string>('')
const date = ref('')
const items = ref<TrendingItemData[]>([])
const loading = ref(false)
const collecting = ref(false)
let timer: number | null = null

interface CollectState {
  active: boolean
  date: string
  stage: string
  method: string
  error: string | null
  updated_at: string | null
}

const stageLabel: Record<string, string> = {
  fetching: '正在抓取…',
  summarizing: '正在生成 AI 说明…',
  done: '完成',
}

function sourceDef(key: string): TrendingSourceDef | undefined {
  return sources.value.find((s) => s.key === key)
}

const anyActive = () => Object.values(states.value).some((s) => s.active)

async function loadSources() {
  const data = await api.get<{ sources: TrendingSourceDef[]; states: Record<string, CollectState> }>('/api/v1/trending/sources')
  sources.value = data.sources.filter((s) => s.enabled)
  states.value = data.states
  if (!activeSource.value || !sources.value.some((s) => s.key === activeSource.value)) {
    activeSource.value = sources.value[0]?.key ?? ''
  }
}

async function loadItems() {
  if (!activeSource.value) return
  loading.value = true
  try {
    const data = await api.get<{ date: string; items: TrendingItemData[] }>(
      `/api/v1/trending/items?source=${encodeURIComponent(activeSource.value)}`,
    )
    items.value = data.items
    date.value = data.date
  } finally {
    loading.value = false
  }
}

async function switchSource(key: string) {
  activeSource.value = key
  await loadItems()
}

async function collectAll() {
  collecting.value = true
  try {
    await api.post('/api/v1/trending/collect', { source: '__all__' })
    message.info('开始采集全部启用的来源')
    await loadSources()
    startPolling()
  } finally {
    collecting.value = false
  }
}

async function collectOne(key: string) {
  collecting.value = true
  try {
    await api.post('/api/v1/trending/collect', { source: key })
    message.info(`开始采集「${sourceDef(key)?.name ?? key}」`)
    await loadSources()
    startPolling()
  } finally {
    collecting.value = false
  }
}

function startPolling() {
  if (timer) return
  timer = window.setInterval(async () => {
    await loadSources()
    if (!anyActive()) {
      await loadItems()
      if (timer) { window.clearInterval(timer); timer = null }
    }
  }, 3000)
}

async function toJob(item: TrendingItemData) {
  const created = await api.post<{ id: number }>(`/api/v1/trending/${item.id}/to-job`)
  message.success(`任务 #${created.id} 已创建，正在生成文章`)
  await router.push(`/jobs/${created.id}`)
}

/** 按来源类型渲染条目的指标行（GitHub：语言 + Star；HN：分数/评论；其它：不显示）。 */
function metrics(item: TrendingItemData): string {
  const e = item.extra || {}
  const type = sourceDef(item.source_key)?.type
  if (type === 'github_trending') {
    const parts: string[] = []
    if (e.stars != null) parts.push(`★ ${e.stars}`)
    if (e.stars_today != null) parts.push(`今日 +${e.stars_today}`)
    if (e.forks != null) parts.push(`fork ${e.forks}`)
    return parts.join(' · ')
  }
  if (type === 'hacker_news') {
    const parts: string[] = []
    if (e.points != null) parts.push(`${e.points} 分`)
    if (e.comments != null) parts.push(`${e.comments} 评论`)
    return parts.join(' · ')
  }
  return ''
}

onMounted(async () => {
  await loadSources()
  await loadItems()
  if (anyActive()) startPolling()
})

onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})

watch(activeSource, () => loadItems())
</script>

<template>
  <div style="max-width: 1100px; margin: 0 auto">
    <n-card>
      <template #header>
        热点搜集
        <n-text depth="3" style="font-size: 13px">{{ date ? ` · ${date}` : '' }}</n-text>
      </template>
      <template #header-extra>
        <n-space size="small">
          <n-tag v-for="(s, key) in states" v-show="s.active" :key="key" type="info" size="small" :bordered="false">
            {{ sourceDef(String(key))?.name }}：{{ stageLabel[s.stage] || '采集中…' }}
          </n-tag>
          <n-button size="small" :loading="collecting || anyActive()" @click="collectOne(activeSource)">采集当前来源</n-button>
          <n-button type="primary" size="small" :loading="collecting || anyActive()" @click="collectAll">采集全部来源</n-button>
        </n-space>
      </template>

      <n-tabs v-if="sources.length" type="segment" :value="activeSource" @update:value="switchSource">
        <n-tab v-for="s in sources" :key="s.key" :name="s.key">{{ s.name }}</n-tab>
      </n-tabs>

      <n-alert
        v-for="(s, key) in states" v-show="s.error" :key="key" type="error" closable style="margin-top: 12px"
        @close="states[key].error = null"
      >
        {{ sourceDef(String(key))?.name }}：{{ s.error }}
      </n-alert>

      <n-empty
        v-if="!items.length && !loading && !anyActive()"
        :description="`「${sourceDef(activeSource)?.name ?? activeSource}」还没有数据，点右上角采集。`"
        style="margin: 40px 0"
      />

      <n-list :show-divider="false" :loading="loading" style="margin-top: 8px">
        <n-list-item v-for="item in items" :key="item.id">
          <div style="display: flex; gap: 14px; align-items: flex-start; width: 100%">
            <n-text depth="3" style="width: 28px; text-align: right; font-weight: 600">{{ item.rank }}</n-text>
            <div style="flex: 1; min-width: 0">
              <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap">
                <a :href="item.url" target="_blank" style="color: #818cf8; font-weight: 600">{{ item.title }}</a>
                <n-tag v-if="item.extra?.language" size="tiny" :bordered="false">{{ item.extra.language }}</n-tag>
                <n-text v-if="metrics(item)" depth="3" style="font-size: 12px">{{ metrics(item) }}</n-text>
              </div>
              <n-text depth="3" style="display: block; font-size: 13px; margin-top: 2px">
                {{ item.ai_summary || item.description || '（暂无说明）' }}
              </n-text>
            </div>
            <n-button size="small" type="primary" ghost @click="toJob(item)">写篇文章</n-button>
          </div>
        </n-list-item>
      </n-list>
    </n-card>
  </div>
</template>
