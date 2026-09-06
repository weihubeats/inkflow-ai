<script setup lang="ts">
import { h, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { NButton, NProgress, NTag, NText, useDialog, useMessage } from 'naive-ui'
import type { DataTableColumns } from 'naive-ui'
import { api } from '../api/client'
import type { JobListItem } from '../api/types'
import { useMetaStore } from '../store/meta'
import { fmtTime, statusMeta } from '../utils/ui'

const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const meta = useMetaStore()

// ---- 新建任务表单 ----
const url = ref('')
const userRequirements = ref('')
const generationMode = ref<string | null>('creative')
const sourceTextOverride = ref('')
const submitting = ref(false)

function detectSourceType(u: string): string {
  try {
    const host = new URL(u.startsWith('http') ? u : `https://${u}`).hostname.toLowerCase()
    if (host === 'twitter.com' || host === 'x.com' || host.endsWith('.twitter.com')) return 'twitter'
    if (host === 'github.com' || host.endsWith('.github.com')) return 'github'
    return 'blog'
  } catch {
    return ''
  }
}

async function submit() {
  if (!url.value.trim()) {
    message.warning('请输入素材链接')
    return
  }
  submitting.value = true
  try {
    const created = await api.post<{ id: number }>('/api/v1/jobs', {
      url: url.value.trim(),
      user_requirements: userRequirements.value.trim() || undefined,
      source_text_override: sourceTextOverride.value.trim() || undefined,
      generation_mode: generationMode.value ?? 'creative',
    })
    message.success(`任务 #${created.id} 已创建`)
    url.value = ''
    userRequirements.value = ''
    sourceTextOverride.value = ''
    await router.push(`/jobs/${created.id}`)
  } finally {
    submitting.value = false
  }
}

// ---- 任务列表（3 秒轮询 + 分页） ----
const jobs = ref<JobListItem[]>([])
const total = ref(0)
const statusFilter = ref<string | null>(null)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
let timer: number | null = null

const statusOptions = [
  { label: '全部', value: '' },
  { label: '排队中', value: 'queued' },
  { label: '生成中', value: 'processing' },
  { label: '已完成', value: 'done' },
  { label: '失败', value: 'failed' },
  { label: '已取消', value: 'cancelled' },
]

async function loadJobs() {
  loading.value = true
  try {
    const qs = new URLSearchParams({
      limit: String(pageSize.value),
      offset: String((page.value - 1) * pageSize.value),
    })
    if (statusFilter.value) qs.set('status', statusFilter.value)
    const data = await api.get<{ items: JobListItem[]; total: number }>(`/api/v1/jobs?${qs}`)
    jobs.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function onFilterChange() {
  page.value = 1
  loadJobs()
}

function onPageChange(p: number) {
  page.value = p
  loadJobs()
}

function onPageSizeChange(ps: number) {
  pageSize.value = ps
  page.value = 1
  loadJobs()
}

async function removeJob(job: JobListItem) {
  dialog.error({
    title: '删除任务',
    content: `任务 #${job.id} 及生成结果将被删除，导出的 Markdown 文件也会一并清理，确定？`,
    positiveText: '删除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await api.del(`/api/v1/jobs/${job.id}`)
      message.success(`任务 #${job.id} 已删除`)
      await loadJobs()
    },
  })
}

const columns = ref<DataTableColumns<JobListItem>>([
  { title: '#', key: 'id', width: 60 },
  {
    title: '素材',
    key: 'url',
    ellipsis: { tooltip: true },
    render: (row) =>
      h('a', { style: 'color: #818cf8; cursor: pointer', onClick: () => router.push(`/jobs/${row.id}`) }, row.url),
  },
  {
    title: '来源',
    key: 'source_type',
    width: 110,
    render: (row) => h(NTag, { size: 'small', bordered: false }, { default: () => meta.sourceTypeLabel(row.source_type) }),
  },
  {
    title: '状态',
    key: 'status',
    width: 190,
    render: (row) => {
      const s = statusMeta(row.status)
      return h('div', { style: 'display:flex;align-items:center;gap:8px' }, [
        h(NTag, { size: 'small', type: s.type, bordered: false }, { default: () => s.label }),
        row.status === 'processing' && row.progress?.pct != null
          ? h(NProgress, { type: 'line', percentage: row.progress.pct, showIndicator: false, style: 'width:70px' })
          : null,
      ])
    },
  },
  {
    title: '模式',
    key: 'generation_mode',
    width: 90,
    render: (row) => h(NText, { depth: 3 }, { default: () => (row.generation_mode === 'faithful' ? '忠实译' : '创作') }),
  },
  {
    title: '评分',
    key: 'rating',
    width: 70,
    render: (row) => (row.rating != null ? String(row.rating) : '—'),
  },
  { title: '创建时间', key: 'created_at', width: 120, render: (row) => fmtTime(row.created_at) },
  {
    title: '',
    key: 'actions',
    width: 140,
    render: (row) =>
      h('div', { style: 'display:flex;gap:4px;justify-content:flex-end' }, [
        row.article_file
          ? h(
              NButton,
              {
                size: 'tiny',
                quaternary: true,
                type: 'primary',
                onClick: () => router.push({ name: 'articles', query: { file: row.article_file } }),
              },
              { default: () => '文章' },
            )
          : null,
        h(NButton, { size: 'tiny', quaternary: true, type: 'error', onClick: () => removeJob(row) }, { default: () => '删除' }),
      ]),
  },
])

onMounted(async () => {
  await meta.ensure()
  await loadJobs()
  timer = window.setInterval(() => {
    if (document.visibilityState === 'visible') loadJobs()
  }, 3000)
})

onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <div style="max-width: 1100px; margin: 0 auto">
    <!-- 新建任务 -->
    <n-card title="新建生成任务" style="margin-bottom: 20px">
      <n-form label-placement="top">
        <n-grid :cols="24" :x-gap="12">
          <n-form-item-gi :span="16" label="素材链接（GitHub 仓库 / 博客文章 / 推文）">
            <n-input v-model:value="url" placeholder="https://github.com/owner/repo 或文章链接" @keydown.enter="submit" />
          </n-form-item-gi>
          <n-form-item-gi :span="8" label="生成模式">
            <n-radio-group v-model:value="generationMode">
              <n-radio value="creative">创作</n-radio>
              <n-radio value="faithful">忠实译</n-radio>
            </n-radio-group>
          </n-form-item-gi>
          <n-form-item-gi :span="24" label="写作要求（可选）">
            <n-input
              v-model:value="userRequirements"
              type="textarea"
              :rows="2"
              placeholder="例如：侧重安装教程、面向初中级读者、标题往悬念方向写"
            />
          </n-form-item-gi>
        </n-grid>
        <n-collapse-transition :show="detectSourceType(url) === 'twitter'">
          <n-alert type="warning" style="margin-bottom: 12px">
            Twitter/X 链接无法自动抓取，请把推文内容粘贴到这里
          </n-alert>
          <n-input v-model:value="sourceTextOverride" type="textarea" :rows="4" placeholder="粘贴推文正文…" style="margin-bottom: 12px" />
        </n-collapse-transition>
        <div style="display: flex; gap: 12px; align-items: center">
          <n-button type="primary" :loading="submitting" @click="submit">开始生成</n-button>
          <n-text v-if="detectSourceType(url)" depth="3">识别来源：{{ meta.sourceTypeLabel(detectSourceType(url)) }}</n-text>
        </div>
      </n-form>
    </n-card>

    <!-- 任务列表 -->
    <n-card>
      <template #header>
        任务列表
        <n-text depth="3" style="font-size: 13px">（共 {{ total }} 条，3 秒自动刷新）</n-text>
      </template>
      <template #header-extra>
        <n-select
          v-model:value="statusFilter"
          :options="statusOptions"
          size="small"
          style="width: 130px"
          placeholder="全部"
          clearable
          @update:value="onFilterChange"
        />
      </template>
      <n-data-table :columns="columns" :data="jobs" :loading="loading" :bordered="false" size="small" :row-key="(r: JobListItem) => r.id" />
      <div style="display: flex; justify-content: flex-end; margin-top: 12px">
        <n-pagination
          v-model:page="page"
          v-model:page-size="pageSize"
          :item-count="total"
          :page-sizes="[10, 20, 50, 100]"
          show-size-picker
          size="small"
          @update:page="onPageChange"
          @update:page-size="onPageSizeChange"
        />
      </div>
    </n-card>
  </div>
</template>
