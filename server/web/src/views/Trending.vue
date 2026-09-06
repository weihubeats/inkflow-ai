<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useMessage } from 'naive-ui'
import { api } from '../api/client'
import type { TrendingItemData, TrendingSourceDef } from '../api/types'

const router = useRouter()
const message = useMessage()

const sources = ref<TrendingSourceDef[]>([])
const categories = ref<Record<string, string>>({})
const activeCategory = ref<string>('')
const states = ref<Record<string, CollectState>>({})
const activeSource = ref<string>('')
const date = ref('')
const items = ref<TrendingItemData[]>([])
const itemsTotal = ref(0)
const kindCounts = ref<Record<string, number>>({})
const activeKind = ref<string>('')
const page = ref(1)
const pageSize = ref(12)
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
  last_collect_at?: string | null
}

const stageLabel: Record<string, string> = {
  fetching: '抓取中',
  summarizing: '生成说明中',
  done: '完成',
}

// 按分类筛选后的来源
const visibleSources = computed(() =>
  sources.value.filter((s) => !activeCategory.value || s.category === activeCategory.value),
)

const categoryTabs = computed(() => {
  const used = new Set(sources.value.map((s) => s.category).filter(Boolean))
  return [{ key: '', label: '全部' }, ...Object.entries(categories.value)
    .filter(([key]) => used.has(key))
    .map(([key, label]) => ({ key, label }))]
})

function sourceDef(key: string): TrendingSourceDef | undefined {
  return sources.value.find((s) => s.key === key)
}

const anyActive = () => Object.values(states.value).some((s) => s.active)
const activeCollecting = computed(() => {
  const s = states.value[activeSource.value]
  return collecting.value || !!s?.active
})

async function loadSources() {
  const data = await api.get<{ sources: TrendingSourceDef[]; categories: Record<string, string>; states: Record<string, CollectState> }>('/api/v1/trending/sources')
  sources.value = data.sources.filter((s) => s.enabled)
  categories.value = data.categories ?? {}
  states.value = data.states
  // 当前来源被筛掉或不存在时，回到筛选结果里的第一个
  if (!visibleSources.value.some((s) => s.key === activeSource.value)) {
    activeSource.value = visibleSources.value[0]?.key ?? ''
  }
}

async function loadItems() {
  if (!activeSource.value) {
    items.value = []
    itemsTotal.value = 0
    return
  }
  loading.value = true
  try {
    const qs = new URLSearchParams({
      source: activeSource.value,
      limit: String(pageSize.value),
      offset: String((page.value - 1) * pageSize.value),
    })
    if (activeKind.value) qs.set('kind', activeKind.value)
    const data = await api.get<{ date: string; total: number; items: TrendingItemData[]; kind_counts?: Record<string, number> }>(
      `/api/v1/trending/items?${qs}`,
    )
    items.value = data.items
    itemsTotal.value = data.total ?? data.items.length
    kindCounts.value = data.kind_counts ?? {}
    date.value = data.date
  } finally {
    loading.value = false
  }
}

function onPageChange(p: number) {
  page.value = p
  loadItems()
}

function onPageSizeChange(ps: number) {
  pageSize.value = ps
  page.value = 1
  loadItems()
}

function selectSource(key: string) {
  if (activeSource.value === key) return
  activeSource.value = key
  activeKind.value = ''
  page.value = 1
  loadItems()
}

function setCategory(key: string) {
  activeCategory.value = key
  if (!visibleSources.value.some((s) => s.key === activeSource.value)) {
    activeSource.value = visibleSources.value[0]?.key ?? ''
    page.value = 1
    loadItems()
  }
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

/** 内容类型徽标（微信热文榜：文章 / 图文 / 视频，URL 启发式划分）。 */
const KIND_ORDER = ['article', 'image', 'video']
const KIND_META: Record<string, { label: string; icon: string }> = {
  article: { label: '文章', icon: '📝' },
  image: { label: '图文', icon: '🖼' },
  video: { label: '视频', icon: '🎬' },
}

function kindOf(item: TrendingItemData): string {
  const k = (item.extra || {}).kind
  return typeof k === 'string' && KIND_META[k] ? k : ''
}

const kindTabs = computed(() => {
  const tabs = KIND_ORDER.filter((k) => (kindCounts.value[k] ?? 0) > 0)
    .map((k) => ({ key: k, label: `${KIND_META[k].icon} ${KIND_META[k].label}`, count: kindCounts.value[k] }))
  return tabs.length ? [{ key: '', label: '全部', count: itemsTotal.value }, ...tabs] : []
})

function setKind(key: string) {
  if (activeKind.value === key) return
  activeKind.value = key
  page.value = 1
  loadItems()
}

/** 按来源类型渲染条目的指标行。 */
function metrics(item: TrendingItemData): string {
  const e = (item.extra || {}) as Record<string, unknown>
  const type = sourceDef(item.source_key)?.type
  const parts: string[] = []
  if (type === 'github_trending') {
    if (e.stars != null) parts.push(`★ ${e.stars}`)
    if (e.stars_today != null) parts.push(`今日 +${e.stars_today}`)
    if (e.forks != null) parts.push(`fork ${e.forks}`)
  } else if (type === 'hacker_news') {
    if (e.points != null) parts.push(`${e.points} 分`)
    if (e.comments != null) parts.push(`${e.comments} 评`)
  } else if (type === 'v2ex_hot') {
    if (e.node) parts.push(`#${e.node}`)
    if (e.replies != null) parts.push(`${e.replies} 回复`)
  } else if (type === 'reddit_hot') {
    if (e.subreddit) parts.push(`r/${e.subreddit}`)
    if (e.score != null) parts.push(`${e.score} 分`)
    if (e.comments != null) parts.push(`${e.comments} 评`)
  } else if (type === 'x_trends') {
    if (e.volume != null) parts.push(`${Number(e.volume).toLocaleString()} 条帖子`)
  } else if (type === 'wechat_hot') {
    if (e.heat) parts.push(`🔥 ${e.heat}阅读`)
    if (e.author) parts.push(`👤 ${e.author}`)
  }
  return parts.join(' · ')
}

function fmtLast(iso?: string | null): string {
  if (!iso) return '未采集'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '未采集'
  const pad = (n: number) => String(n).padStart(2, '0')
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`
  const now = new Date()
  if (d.toDateString() === now.toDateString()) return `今天 ${hm} 采集`
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hm} 采集`
}

onMounted(async () => {
  await loadSources()
  await loadItems()
  if (anyActive()) startPolling()
})

onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <div style="max-width: 1200px; margin: 0 auto">
    <!-- 顶栏 -->
    <div style="display: flex; align-items: center; gap: 12px; margin-bottom: 16px">
      <h2 style="margin: 0; font-size: 18px">热点搜集</h2>
      <n-text depth="3" style="font-size: 13px">{{ date }}</n-text>
      <n-tag v-for="(s, key) in states" v-show="s.active" :key="key" type="info" size="small" :bordered="false">
        {{ sourceDef(String(key))?.name }}：{{ stageLabel[s.stage] || '采集中…' }}
      </n-tag>
      <div style="flex: 1" />
      <n-button size="small" :loading="activeCollecting" @click="collectOne(activeSource)">采集当前</n-button>
      <n-button type="primary" size="small" :loading="collecting || anyActive()" @click="collectAll">采集全部来源</n-button>
    </div>

    <div style="display: flex; gap: 16px; align-items: flex-start">
      <!-- 左侧：分类筛选 + 来源导航 -->
      <div style="width: 220px; flex-shrink: 0">
        <n-card size="small" :bordered="true">
          <n-text depth="3" style="font-size: 12px">按类型筛选</n-text>
          <div style="display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 12px">
            <n-tag
              v-for="c in categoryTabs" :key="c.key"
              :type="activeCategory === c.key ? 'primary' : 'default'"
              :bordered="activeCategory !== c.key" size="small" round
              style="cursor: pointer" @click="setCategory(c.key)"
            >
              {{ c.label }}
            </n-tag>
          </div>
          <n-text depth="3" style="font-size: 12px">来源（{{ visibleSources.length }}）</n-text>
          <div style="display: flex; flex-direction: column; gap: 4px; margin-top: 8px">
            <div
              v-for="s in visibleSources" :key="s.key"
              class="source-item"
              :class="{ active: s.key === activeSource }"
              @click="selectSource(s.key)"
            >
              <div style="flex: 1; min-width: 0">
                <div style="display: flex; align-items: center; gap: 6px">
                  <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap">{{ s.name }}</span>
                  <n-spin v-if="states[s.key]?.active" :size="12" />
                  <n-badge v-else-if="states[s.key]?.error" dot type="error" />
                </div>
                <div style="font-size: 11px; color: rgba(255, 255, 255, 0.35); margin-top: 1px">
                  {{ fmtLast(states[s.key]?.last_collect_at) }}
                </div>
              </div>
            </div>
          </div>
        </n-card>
      </div>

      <!-- 右侧：条目卡片网格 -->
      <div style="flex: 1; min-width: 0">
        <n-alert
          v-for="(s, key) in states" v-show="s.error && key === activeSource" :key="key"
          type="error" closable style="margin-bottom: 12px" @close="states[key].error = null"
        >
          {{ s.error }}
        </n-alert>

        <n-empty
          v-if="!items.length && !loading && !anyActive()"
          :description="activeSource
            ? `「${sourceDef(activeSource)?.name}」还没有数据，点右上角「采集当前」。`
            : '当前筛选下没有来源。'"
          style="margin: 60px 0"
        />

        <n-spin :show="loading">
          <div v-if="kindTabs.length" style="display: flex; gap: 6px; margin-bottom: 12px">
            <n-tag
              v-for="t in kindTabs" :key="t.key"
              :type="activeKind === t.key ? 'primary' : 'default'"
              :bordered="activeKind !== t.key" size="small" round
              style="cursor: pointer" @click="setKind(t.key)"
            >
              {{ t.label }} {{ t.count }}
            </n-tag>
          </div>
          <n-grid :cols="3" :x-gap="12" :y-gap="12" responsive="screen" item-responsive>
            <n-gi v-for="item in items" :key="item.id" span="3 s:1 m:1">
              <div class="item-card">
                <div style="display: flex; gap: 10px; align-items: flex-start">
                  <span class="rank">{{ item.rank }}</span>
                  <a class="title" :href="item.url" target="_blank" :title="item.title">{{ item.title }}</a>
                  <n-tag v-if="kindOf(item)" size="tiny" :bordered="false" style="flex-shrink: 0">
                    {{ KIND_META[kindOf(item)].icon }} {{ KIND_META[kindOf(item)].label }}
                  </n-tag>
                </div>
                <n-text v-if="metrics(item)" depth="3" style="font-size: 12px">{{ metrics(item) }}</n-text>
                <n-text depth="3" class="summary">{{ item.ai_summary || item.description || '（暂无说明）' }}</n-text>
                <div style="display: flex; justify-content: flex-end">
                  <n-button size="tiny" type="primary" ghost @click="toJob(item)">写篇文章</n-button>
                </div>
              </div>
            </n-gi>
          </n-grid>
          <div v-if="itemsTotal > 0" style="display: flex; justify-content: flex-end; margin-top: 12px">
            <n-pagination
              v-model:page="page"
              v-model:page-size="pageSize"
              :item-count="itemsTotal"
              :page-sizes="[9, 12, 24, 48]"
              show-size-picker
              size="small"
              @update:page="onPageChange"
              @update:page-size="onPageSizeChange"
            />
          </div>
        </n-spin>
      </div>
    </div>
  </div>
</template>

<style scoped>
.source-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 7px 10px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13px;
  color: rgba(255, 255, 255, 0.82);
}
.source-item:hover {
  background: rgba(255, 255, 255, 0.06);
}
.source-item.active {
  background: rgba(99, 102, 241, 0.22);
  color: #a5b4fc;
  font-weight: 600;
}
.item-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
  height: 100%;
  padding: 14px;
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.03);
}
.item-card:hover {
  border-color: rgba(99, 102, 241, 0.5);
}
.rank {
  min-width: 24px;
  font-size: 16px;
  font-weight: 700;
  color: #6366f1;
  text-align: center;
}
.title {
  color: #c7d2fe;
  font-weight: 600;
  font-size: 13px;
  line-height: 1.4;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
.summary {
  font-size: 12px;
  line-height: 1.6;
  flex: 1;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
}
</style>
