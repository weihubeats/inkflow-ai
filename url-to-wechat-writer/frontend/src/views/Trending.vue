<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useMessage } from 'naive-ui'
import { api } from '../api/client'
import type { TrendingRepoItem } from '../api/types'

const router = useRouter()
const message = useMessage()

const date = ref('')
const repos = ref<TrendingRepoItem[]>([])
const state = ref<{ active: boolean; stage: string; method: string; error: string | null; updated_at: string | null }>({
  active: false, stage: '', method: '', error: null, updated_at: null,
})
const loading = ref(false)
const collecting = ref(false)
let timer: number | null = null

const stageLabel: Record<string, string> = {
  fetching: '正在抓取热榜…',
  summarizing: '正在生成 AI 说明…',
  done: '收集完成',
}

async function load() {
  loading.value = true
  try {
    const qs = date.value ? `?date=${date.value}` : ''
    const data = await api.get<{ date: string; state: typeof state.value; repos: TrendingRepoItem[] }>(`/api/v1/trending${qs}`)
    repos.value = data.repos
    state.value = data.state
    if (!date.value) date.value = data.date
  } finally {
    loading.value = false
  }
}

async function collect() {
  collecting.value = true
  try {
    await api.post('/api/v1/trending/collect')
    message.info('开始收集，抓取完成后自动生成 AI 说明')
    await load()
    startPolling()
  } finally {
    collecting.value = false
  }
}

function startPolling() {
  if (timer) return
  timer = window.setInterval(async () => {
    if (!state.value.active) {
      if (timer) { window.clearInterval(timer); timer = null }
    }
    await load()
  }, 3000)
}

async function toJob(repo: TrendingRepoItem) {
  const created = await api.post<{ id: number }>(`/api/v1/trending/${repo.id}/to-job`)
  message.success(`任务 #${created.id} 已创建，正在生成文章`)
  await router.push(`/jobs/${created.id}`)
}

onMounted(async () => {
  await load()
  if (state.value.active) startPolling()
})

onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <div style="max-width: 1100px; margin: 0 auto">
    <n-card title="GitHub 热点搜集">
      <template #header-extra>
        <n-space size="small">
          <n-text depth="3" style="font-size: 13px">{{ date }}</n-text>
          <n-tag v-if="state.active" type="info" size="small" :bordered="false">{{ stageLabel[state.stage] || '收集中…' }}</n-tag>
          <n-button type="primary" size="small" :loading="collecting || state.active" @click="collect">
            {{ repos.length ? '重新采集今日热榜' : '采集今日热榜' }}
          </n-button>
        </n-space>
      </template>

      <n-alert v-if="state.error" type="error" closable style="margin-bottom: 12px">{{ state.error }}</n-alert>

      <n-empty
        v-if="!repos.length && !state.active && !loading"
        description="今天还没有采集。点右上角「采集今日热榜」，自动抓取 GitHub Trending 并生成中文说明。"
        style="margin: 40px 0"
      />

      <n-list :show-divider="false" :loading="loading">
        <n-list-item v-for="repo in repos" :key="repo.id">
          <div style="display: flex; gap: 14px; align-items: flex-start; width: 100%">
            <n-text depth="3" style="width: 28px; text-align: right; font-weight: 600">{{ repo.rank }}</n-text>
            <div style="flex: 1; min-width: 0">
              <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap">
                <a :href="repo.url" target="_blank" style="color: #818cf8; font-weight: 600">{{ repo.owner }}/{{ repo.repo }}</a>
                <n-tag v-if="repo.language" size="tiny" :bordered="false">{{ repo.language }}</n-tag>
                <n-text depth="3" style="font-size: 12px">
                  ★ {{ repo.stars ?? '—' }}<template v-if="repo.stars_today">（今日 +{{ repo.stars_today }}）</template>
                </n-text>
              </div>
              <n-text depth="3" style="display: block; font-size: 13px; margin-top: 2px">
                {{ repo.ai_summary || repo.github_description || '（暂无说明）' }}
              </n-text>
            </div>
            <n-button size="small" type="primary" ghost @click="toJob(repo)">写篇文章</n-button>
          </div>
        </n-list-item>
      </n-list>
    </n-card>
  </div>
</template>
