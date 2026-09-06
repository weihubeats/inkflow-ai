<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useDialog, useMessage } from 'naive-ui'
import { api } from '../api/client'
import type { ArticleDetail, ArticleItem } from '../api/types'
import { fmtTime } from '../utils/ui'

const route = useRoute()
const router = useRouter()
const message = useMessage()
const dialog = useDialog()

const articles = ref<ArticleItem[]>([])
const total = ref(0)
const loading = ref(false)
const keyword = ref('')
const page = ref(1)
const pageSize = ref(10)

async function load() {
  loading.value = true
  try {
    const qs = new URLSearchParams({
      limit: String(pageSize.value),
      offset: String((page.value - 1) * pageSize.value),
    })
    if (keyword.value.trim()) qs.set('q', keyword.value.trim())
    const data = await api.get<{ items: ArticleItem[]; total: number }>(`/api/v1/articles?${qs}`)
    articles.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function onSearch() {
  page.value = 1
  load()
}

function onPageChange(p: number) {
  page.value = p
  load()
}

function onPageSizeChange(ps: number) {
  pageSize.value = ps
  page.value = 1
  load()
}

const highlightFile = computed(() => (route.query.file as string) || '')

// ---- 预览 ----
const previewVisible = ref(false)
const previewTitle = ref('')
const previewHtml = ref('')
const previewLoading = ref(false)

function rewriteImageRefs(md: string): string {
  return md.replace(/]\(\.\/images\//g, '](/api/v1/articles/images/')
}

async function openPreview(a: ArticleItem) {
  previewTitle.value = a.title
  previewVisible.value = true
  previewLoading.value = true
  previewHtml.value = ''
  try {
    const d = await api.get<ArticleDetail>(`/api/v1/articles/${encodeURIComponent(a.filename)}`)
    const r = await api.post<{ html: string }>('/api/v1/render/wechat', {
      content: rewriteImageRefs(d.content),
    })
    previewHtml.value = r.html
  } finally {
    previewLoading.value = false
  }
}

const previewSrcdoc = computed(() => {
  return `<!doctype html><html><head><meta charset="utf-8"><style>body{font-family:-apple-system,'PingFang SC',sans-serif;padding:16px;max-width:640px;margin:0 auto;line-height:1.8;background:#fff;color:#111}</style></head><body>${previewHtml.value}</body></html>`
})

async function copyMarkdown(a: ArticleItem) {
  const d = await api.get<ArticleDetail>(`/api/v1/articles/${encodeURIComponent(a.filename)}`)
  await navigator.clipboard.writeText(d.content)
  message.success('Markdown 已复制')
}

async function removeArticle(a: ArticleItem) {
  dialog.error({
    title: '删除文章',
    content: `《${a.title}》的 Markdown 文件将被删除（关联任务的配图目录一并清理），确定？`,
    positiveText: '删除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await api.del(`/api/v1/articles/${encodeURIComponent(a.filename)}`)
      message.success(`《${a.title}》已删除`)
      await load()
    },
  })
}

function fmtSize(n: number): string {
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`
  if (n >= 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${n} B`
}

// 从任务列表带 ?file= 跳过来时只高亮该行，不自动弹窗
onMounted(load)
</script>

<template>
  <div style="max-width: 1100px; margin: 0 auto">
    <n-card style="margin-bottom: 20px">
      <template #header>
        文章列表
        <n-text depth="3" style="font-size: 13px">（共 {{ total }} 篇，任务保存终稿/导出后自动落到这里）</n-text>
      </template>
      <template #header-extra>
        <n-space size="small">
          <n-input
            v-model:value="keyword"
            size="small"
            placeholder="搜索标题"
            style="width: 200px"
            clearable
            @keydown.enter="onSearch"
            @clear="onSearch"
          />
          <n-button size="small" @click="onSearch">搜索</n-button>
          <n-button size="small" @click="load">刷新</n-button>
        </n-space>
      </template>
      <n-spin :show="loading">
        <n-empty v-if="!articles.length && !loading" description="还没有文章，去任务台生成并保存终稿即可" />
        <n-list v-else hoverable clickable>
          <n-list-item
            v-for="a in articles" :key="a.filename"
            :style="a.filename === highlightFile ? 'background: rgba(99,102,241,0.10); border-radius: 8px' : ''"
          >
            <template #prefix>
              <n-image
                v-if="a.cover"
                :src="a.cover"
                width="72"
                height="72"
                object-fit="cover"
                style="border-radius: 8px"
              />
              <div v-else class="no-cover">无封面</div>
            </template>
            <n-thing :title="a.title">
              <template #description>
                <n-space size="small" style="font-size: 12px">
                  <n-text depth="3">{{ a.word_count }} 字</n-text>
                  <n-text depth="3">{{ fmtSize(a.size_bytes) }}</n-text>
                  <n-text depth="3">{{ fmtTime(a.updated_at) }}</n-text>
                  <n-button
                    v-if="a.job_id"
                    text size="tiny" type="primary"
                    @click.stop="router.push(`/jobs/${a.job_id}`)"
                  >
                    任务 #{{ a.job_id }}
                  </n-button>
                </n-space>
              </template>
            </n-thing>
            <template #suffix>
              <n-space size="small">
                <n-button size="small" @click="openPreview(a)">预览</n-button>
                <n-button size="small" @click="copyMarkdown(a)">复制 MD</n-button>
                <n-button size="small" type="error" ghost @click="removeArticle(a)">删除</n-button>
              </n-space>
            </template>
          </n-list-item>
        </n-list>
        <div style="display: flex; justify-content: flex-end; margin-top: 12px">
          <n-pagination
            v-model:page="page"
            v-model:page-size="pageSize"
            :item-count="total"
            :page-sizes="[10, 20, 50]"
            show-size-picker
            size="small"
            @update:page="onPageChange"
            @update:page-size="onPageSizeChange"
          />
        </div>
      </n-spin>
    </n-card>

    <n-modal v-model:show="previewVisible" preset="card" :title="previewTitle" style="width: 760px">
      <n-spin :show="previewLoading">
        <iframe
          v-if="previewHtml"
          :srcdoc="previewSrcdoc"
          style="width: 100%; min-height: 60vh; border: 1px solid #333; border-radius: 8px; background: #fff"
        />
        <n-empty v-else-if="!previewLoading" description="暂无内容" />
      </n-spin>
    </n-modal>
  </div>
</template>

<style scoped>
.no-cover {
  width: 72px;
  height: 72px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  color: rgba(255, 255, 255, 0.35);
  border: 1px dashed rgba(255, 255, 255, 0.2);
}
</style>
