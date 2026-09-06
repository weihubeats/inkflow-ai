<script setup lang="ts">
import { computed, h, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NInput, useDialog, useMessage } from 'naive-ui'
import { api } from '../api/client'
import type { ImageAsset, ImageTagCount, JobDetail } from '../api/types'
import { useMetaStore } from '../store/meta'
import { fmtTime, statusMeta } from '../utils/ui'

const route = useRoute()
const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const meta = useMetaStore()

const job = ref<JobDetail | null>(null)
const loading = ref(true)
let timer: number | null = null

const isActive = (j: JobDetail | null) => j != null && ['queued', 'processing'].includes(j.status)

async function load() {
  const id = route.params.id as string
  try {
    job.value = await api.get<JobDetail>(`/api/v1/jobs/${id}`)
    // 用户没有未保存的编辑时，编辑器始终镜像服务端最新内容
    //（覆盖：生成完成时自动填充、重新生成后刷新、切换任务后加载）
    if (!contentDirty.value) content.value = effectiveContent.value
    selectedTitleId.value = job.value?.selected_title_id ?? null
    schedulePreview()
  } catch (e) {
    if ((e as { status?: number }).status === 404) {
      message.error('任务不存在')
      router.replace({ name: 'dashboard' })
    }
  } finally {
    loading.value = false
  }
}

/** 生成中只轻量刷新进度，避免覆盖正在编辑的内容；完成后做一次全量刷新。 */
async function pollTick() {
  if (document.visibilityState !== 'visible' || !job.value || !isActive(job.value)) return
  const id = job.value.id
  const fresh = await api.get<JobDetail>(`/api/v1/jobs/${id}`)
  if (job.value && job.value.id === id) {
    job.value.progress = fresh.progress
    job.value.status = fresh.status
    job.value.error_message = fresh.error_message
    if (!isActive(fresh)) await load()
  }
}

onMounted(async () => {
  await meta.ensure()
  await load()
  timer = window.setInterval(pollTick, 2000)
})

onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
  if (previewTimer) window.clearTimeout(previewTimer)
})

// ---- 进度 chips ----
const visibleSteps = computed(() => meta.jobSteps.filter((s) => s.key !== 'failed'))

function stepIndex(key: string): number {
  return meta.jobSteps.findIndex((s) => s.key === key)
}

function isStepDone(key: string): boolean {
  if (!job.value) return false
  if (job.value.status === 'done') return true
  if (job.value.status === 'failed') {
    // 失败任务：失败前的步骤都算已完成（最后停留的步骤不算）
    return stepIndex(key) < stepIndex(job.value?.progress?.step || 'failed')
  }
  if (job.value.status === 'cancelled') return false
  return stepIndex(key) <= stepIndex(job.value.progress?.step || 'queued')
}

function isStepCurrent(key: string): boolean {
  if (!job.value || job.value.status !== 'processing') return false
  return key === (job.value.progress?.step || 'queued')
}

// ---- 素材理解：关键数据格式化（{value, context} 对象或纯字符串都兼容） ----
const showAllKeyData = ref(false)

const keyDataItems = computed(() => {
  const raw = job.value?.understand?.key_data
  if (!Array.isArray(raw)) return []
  return raw
    .map((d) => {
      if (d && typeof d === 'object') {
        return { value: String((d as { value?: unknown }).value ?? ''), context: String((d as { context?: unknown }).context ?? '') }
      }
      return { value: '', context: String(d) }
    })
    .filter((d) => d.value || d.context)
})

// ---- 阶段降级告警（后端 recorder.warnings 落库，随任务展示失败原因） ----
const stageWarnings = computed(() => {
  const w = (job.value?.prompts_used as Record<string, unknown> | undefined)?.warnings
  return Array.isArray(w) ? w.filter((x): x is string => typeof x === 'string') : []
})

// ---- 标题选择 ----
const selectedTitleId = ref<number | null>(null)

// 全部候选都是占位标题（模型调用失败时的降级产物），提示用户重新生成
const titlesDegraded = computed(() => {
  const ts = job.value?.titles ?? []
  return ts.length > 0 && ts.every((t) => /^(模拟标题|补充标题)\s*\d*$/.test((t.text || '').trim()))
})

async function saveTitle() {
  if (!job.value || !selectedTitleId.value) return
  await api.put(`/api/v1/jobs/${job.value.id}/title`, { title_id: selectedTitleId.value })
  message.success('标题已保存')
  await load()
}

// ---- 正文编辑 ----
const content = ref('')
// 用户改过还没保存时为 true；此时轮询/重载不得覆盖编辑器内容
const contentDirty = ref(false)

const effectiveContent = computed(() => job.value?.final_content || job.value?.article_markdown || '')

function onContentInput(v: string) {
  content.value = v
  contentDirty.value = true
  schedulePreview()
}

// ---- 实时预览 + 复制到公众号（渲染统一走后端，保证与保存结果一致） ----
const viewMode = ref<'split' | 'edit' | 'preview'>('split')
const previewHtml = ref('')
let previewTimer: number | null = null

function schedulePreview() {
  if (previewTimer) window.clearTimeout(previewTimer)
  previewTimer = window.setTimeout(renderPreview, 400)
}

async function renderPreview() {
  const text = content.value
  if (!text.trim()) {
    previewHtml.value = ''
    return
  }
  const d = await api.post<{ html: string }>('/api/v1/render/wechat', { content: text })
  // 防止乱序响应覆盖新内容
  if (text === content.value) previewHtml.value = d.html
}

async function copyForWechat() {
  const d = await api.post<{ html: string }>('/api/v1/render/wechat', { content: content.value })
  const html = d.html
  try {
    // 只写 text/html 一种 flavor：附带 Markdown 原文的 text/plain 会触发
    // 公众号编辑器的「检测到 Markdown 语法」提示
    await navigator.clipboard.write([
      new ClipboardItem({
        'text/html': new Blob([html], { type: 'text/html' }),
      }),
    ])
  } catch {
    // 兜底：隐藏可编辑区域选中后 execCommand 复制富文本
    const holder = document.createElement('div')
    holder.contentEditable = 'true'
    holder.innerHTML = html
    holder.style.position = 'fixed'
    holder.style.left = '-9999px'
    document.body.appendChild(holder)
    const range = document.createRange()
    range.selectNodeContents(holder)
    const sel = window.getSelection()
    sel?.removeAllRanges()
    sel?.addRange(range)
    document.execCommand('copy')
    sel?.removeAllRanges()
    holder.remove()
  }
  message.success('已复制公众号富文本，去公众号编辑器直接粘贴即可')
}

// 从任务列表等处在不同任务间导航时，组件会被复用（路由参数变化），必须重新加载
watch(
  () => route.params.id,
  (nv, ov) => {
    if (nv !== ov && route.name === 'job-detail') {
      contentDirty.value = false
      loading.value = true
      load()
    }
  },
)

async function saveFinal() {
  if (!job.value) return
  await api.put(`/api/v1/jobs/${job.value.id}/content`, {
    content: content.value,
    selected_title_id: selectedTitleId.value,
  })
  message.success('终稿已保存并重新导出')
  contentDirty.value = false
  await load()
}

async function copyText(text: string | null | undefined, label: string) {
  if (!text) {
    message.warning('暂无内容可复制')
    return
  }
  await navigator.clipboard.writeText(text)
  message.success(`${label}已复制`)
}

const previewSrcdoc = computed(() => {
  return `<!doctype html><html><head><meta charset="utf-8"><style>body{font-family:-apple-system,'PingFang SC',sans-serif;padding:16px;max-width:640px;margin:0 auto;line-height:1.8;background:#fff;color:#111}</style></head><body>${previewHtml.value}</body></html>`
})

// ---- 去 AI 味（手动，创作模式） ----
const deaiRunning = ref(false)

async function doDeai() {
  if (!job.value || deaiRunning.value) return
  deaiRunning.value = true
  try {
    message.info('对照 AI 味清单审查改写中，约需一分钟…')
    await api.post(`/api/v1/jobs/${job.value.id}/deai`)
    message.success('去 AI 味完成')
    contentDirty.value = false
    await load()
  } finally {
    deaiRunning.value = false
  }
}

// ---- 段落重写 ----
const rewriteInstructions = ref<Record<string, string>>({})
const rewriting = ref<string | null>(null)

async function rewrite(sectionId: string) {
  if (!job.value) return
  const instruction = (rewriteInstructions.value[sectionId] || '').trim()
  if (!instruction) {
    message.warning('请先填写改写指令')
    return
  }
  rewriting.value = sectionId
  try {
    await api.post(`/api/v1/jobs/${job.value.id}/rewrite`, { section_id: sectionId, instruction })
    message.success('段落已重写')
    contentDirty.value = false
    await load()
  } finally {
    rewriting.value = null
  }
}

// ---- 动作 ----
const acting = ref(false)

async function withActing(fn: () => Promise<void>) {
  acting.value = true
  try {
    await fn()
  } finally {
    acting.value = false
  }
}

function doRetry() {
  if (!job.value) return
  const override = ref('')
  dialog.create({
    title: '重试任务',
    content: () =>
      h('div', { style: 'display:flex;flex-direction:column;gap:8px' }, [
        h('p', { style: 'margin:0' }, '抓取失败的任务可粘贴正文后重试；其它情况直接确认即可。'),
        h(NInput, {
          type: 'textarea',
          rows: 5,
          placeholder: '（可选）粘贴正文，留空则按原链接重新抓取',
          value: override.value,
          'onUpdate:value': (v: string) => (override.value = v),
        }),
      ]),
    positiveText: '重试',
    negativeText: '取消',
    onPositiveClick: () =>
      withActing(async () => {
        await api.post(`/api/v1/jobs/${job.value!.id}/retry`, { source_text_override: override.value || undefined })
        contentDirty.value = false
        message.success('已重新排队')
        await load()
      }),
  })
}

function doRegenerate() {
  if (!job.value) return
  dialog.warning({
    title: '重新生成',
    content: '会清空当前所有生成结果（标题/正文/评分）并从头跑一遍，确定？',
    positiveText: '重新生成',
    negativeText: '取消',
    onPositiveClick: () =>
      withActing(async () => {
        await api.post(`/api/v1/jobs/${job.value!.id}/regenerate`)
        contentDirty.value = false
        message.success('已从头开始生成')
        await load()
      }),
  })
}

async function doCancel() {
  if (!job.value) return
  await withActing(async () => {
    await api.post(`/api/v1/jobs/${job.value!.id}/cancel`)
    message.success('任务已取消')
    await load()
  })
}

async function doExport() {
  if (!job.value) return
  await withActing(async () => {
    const r = await api.post<{ path: string | null }>(`/api/v1/jobs/${job.value!.id}/export`)
    if (r.path) {
      message.success(`已导出到：${r.path}`)
    } else {
      message.warning('任务还没有可导出的内容')
    }
  })
  await load()
}

function doDelete() {
  if (!job.value) return
  dialog.error({
    title: '删除任务',
    content: '任务及生成结果将被删除，导出的 Markdown 文件也会一并清理，确定？',
    positiveText: '删除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await api.del(`/api/v1/jobs/${job.value!.id}`)
      message.success('任务已删除')
      router.replace({ name: 'dashboard' })
    },
  })
}

// ---- 封面（图片库） ----
const coverPickerVisible = ref(false)
const libraryImages = ref<ImageAsset[]>([])
const libraryLoading = ref(false)
const pickedCover = ref<string | null>(null)
const coverUrl = ref('')
const fetchingCoverUrl = ref(false)
const coverTagCloud = ref<ImageTagCount[]>([])
const coverActiveTag = ref<string | null>(null)

async function reloadLibrary() {
  libraryLoading.value = true
  try {
    const qs = new URLSearchParams({ limit: '200' })
    if (coverActiveTag.value) qs.set('tag', coverActiveTag.value)
    const [imgs, tags] = await Promise.all([
      api.get<{ items: ImageAsset[]; total: number }>(`/api/v1/images?${qs}`),
      api.get<{ items: ImageTagCount[] }>('/api/v1/images/tags'),
    ])
    libraryImages.value = imgs.items
    coverTagCloud.value = tags.items
  } finally {
    libraryLoading.value = false
  }
}

function toggleCoverTag(tag: string) {
  coverActiveTag.value = coverActiveTag.value === tag ? null : tag
  reloadLibrary()
}

async function openCoverPicker() {
  pickedCover.value = job.value?.cover_image ?? null
  coverUrl.value = ''
  coverActiveTag.value = null
  coverPickerVisible.value = true
  await reloadLibrary()
}

async function fetchCoverFromUrl() {
  const url = coverUrl.value.trim()
  if (!url) {
    message.warning('请先粘贴图片地址')
    return
  }
  fetchingCoverUrl.value = true
  try {
    const asset = await api.post<ImageAsset>('/api/v1/images/from-url', { url })
    coverUrl.value = ''
    await reloadLibrary()
    pickedCover.value = asset.web_path
    message.success('图片已加入图片库并选中')
  } finally {
    fetchingCoverUrl.value = false
  }
}

async function saveCover() {
  if (!job.value) return
  await api.put(`/api/v1/jobs/${job.value.id}/cover`, { web_path: pickedCover.value })
  message.success(pickedCover.value ? '封面已设置，导出时会自动带上' : '封面已清除')
  coverPickerVisible.value = false
  await load()
}

async function clearCover() {
  if (!job.value) return
  await api.put(`/api/v1/jobs/${job.value.id}/cover`, { web_path: null })
  message.success('封面已清除')
  await load()
}

function insertCoverIntoContent() {
  const cover = job.value?.cover_image
  if (!cover) {
    message.warning('请先选择封面')
    return
  }
  const line = `![封面](${cover})`
  if (!content.value.includes(cover)) {
    content.value = `${line}\n\n${content.value}`.trimStart()
    contentDirty.value = true
    schedulePreview()
  }
  message.success('封面已插入正文开头')
}

// ---- 反馈 ----
const feedbackRating = ref<number | null>(null)
const feedbackComment = ref('')

async function submitFeedback() {
  if (!job.value || !feedbackRating.value) {
    message.warning('请先打分')
    return
  }
  await api.post(`/api/v1/jobs/${job.value.id}/feedback`, {
    rating: feedbackRating.value,
    comment: feedbackComment.value.trim() || undefined,
    content: content.value || undefined,
    selected_title_id: selectedTitleId.value,
  })
  message.success('反馈已保存，可在「风格工场 → 进化」沉淀规则')
  await load()
}
</script>

<template>
  <div style="max-width: 1000px; margin: 0 auto">
    <n-spin :show="loading">
      <template v-if="job">
        <!-- 头部 -->
        <n-page-header :title="job.source_title || `任务 #${job.id}`" @back="router.back()" style="margin-bottom: 12px">
          <template #subtitle>
            <a :href="job.url" target="_blank" style="color: #818cf8">{{ job.url }}</a>
          </template>
          <template #extra>
            <n-space>
              <n-button size="small" :disabled="acting" @click="doRetry">重试</n-button>
              <n-button size="small" :disabled="acting" @click="doRegenerate">重新生成</n-button>
              <n-button v-if="isActive(job)" size="small" type="warning" :disabled="acting" @click="doCancel">取消</n-button>
              <n-button size="small" type="primary" :disabled="acting" @click="doExport">导出</n-button>
              <n-button size="small" type="error" ghost :disabled="acting" @click="doDelete">删除</n-button>
            </n-space>
          </template>
          <n-space size="small" style="margin-top: 4px">
            <n-tag :type="statusMeta(job.status).type" size="small" :bordered="false">{{ statusMeta(job.status).label }}</n-tag>
            <n-tag size="small" :bordered="false">{{ meta.sourceTypeLabel(job.source_type) }}</n-tag>
            <n-tag size="small" :bordered="false">{{ meta.modeLabel(job.generation_mode) }}</n-tag>
            <n-tag v-if="meta.categoryLabel(job.understand?.category)" size="small" :bordered="false">
              {{ meta.categoryLabel(job.understand?.category) }}
            </n-tag>
            <n-text depth="3" style="font-size: 12px">创建于 {{ fmtTime(job.created_at) }}</n-text>
          </n-space>
        </n-page-header>

        <n-alert v-if="job.status === 'failed' && job.error_message" type="error" style="margin-bottom: 16px" closable>
          {{ job.error_message }}
        </n-alert>

        <n-alert v-if="stageWarnings.length" type="warning" style="margin-bottom: 16px">
          <div style="font-weight: 600; margin-bottom: 4px">生成过程出现 {{ stageWarnings.length }} 项降级（可重新生成重试）</div>
          <ul style="margin: 0; padding-left: 18px">
            <li v-for="(w, i) in stageWarnings" :key="i" style="font-size: 13px; margin-bottom: 2px">{{ w }}</li>
          </ul>
        </n-alert>

        <!-- 进度：紧凑 chips（自适应换行，不横向溢出） -->
        <n-card size="small" style="margin-bottom: 16px">
          <div class="step-chips">
            <span
              v-for="s in visibleSteps" :key="s.key"
              class="step-chip"
              :class="{ done: isStepDone(s.key), current: isStepCurrent(s.key) }"
            >
              <span v-if="isStepDone(s.key)" class="step-check">✓</span>
              <span v-else-if="isStepCurrent(s.key) && isActive(job)" class="step-spin" />
              {{ s.label }}
            </span>
            <span v-if="job.status === 'failed'" class="step-chip failed">✕ 处理失败</span>
          </div>
          <n-progress
            v-if="isActive(job)"
            type="line"
            :percentage="job.progress?.pct ?? 0"
            indicator-placement="inside"
            style="margin-top: 12px"
          />
          <n-text v-if="job.progress?.detail" depth="3" style="font-size: 12px">{{ job.progress.detail }}</n-text>
        </n-card>

        <!-- 理解结果 -->
        <n-card v-if="job.summary || job.understand?.summary" title="素材理解" size="small" style="margin-bottom: 16px">
          <p style="margin: 0 0 8px; line-height: 1.7">{{ job.understand?.summary || job.summary }}</p>
          <ul v-if="job.understand?.key_points?.length" style="margin: 0; padding-left: 18px">
            <li v-for="(p, i) in job.understand.key_points" :key="i" style="font-size: 13px; margin-bottom: 2px">{{ p }}</li>
          </ul>
          <template v-if="keyDataItems.length">
            <n-divider style="margin: 10px 0 8px" />
            <n-text depth="3" style="font-size: 12px">关键数据（正文只允许使用这些素材里的数字）</n-text>
            <div class="kd-list">
              <div v-for="(d, i) in (showAllKeyData ? keyDataItems : keyDataItems.slice(0, 6))" :key="i" class="kd-row">
                <span class="kd-value">{{ d.value || '·' }}</span>
                <span class="kd-context">{{ d.context }}</span>
              </div>
            </div>
            <n-button
              v-if="keyDataItems.length > 6" text size="tiny" type="primary"
              style="margin-top: 4px" @click="showAllKeyData = !showAllKeyData"
            >
              {{ showAllKeyData ? '收起' : `展开全部 ${keyDataItems.length} 条` }}
            </n-button>
          </template>
        </n-card>

        <!-- 标题候选 -->
        <n-card v-if="job.titles.length" title="标题候选（选择一个用于导出文件名与终稿）" size="small" style="margin-bottom: 16px">
          <n-alert v-if="titlesDegraded" type="warning" style="margin-bottom: 12px">
            标题生成时模型调用失败，当前为占位标题，请勿直接使用。
            <n-button size="tiny" type="warning" ghost style="margin-left: 8px" @click="doRegenerate">
              重新生成
            </n-button>
          </n-alert>
          <n-radio-group v-model:value="selectedTitleId" style="display: flex; flex-direction: column; gap: 4px">
            <div v-for="t in job.titles" :key="t.id" style="display: flex; align-items: center; gap: 8px">
              <n-radio :value="t.id" style="flex: 1">
                {{ t.text }}
                <n-tag v-if="t.style" size="tiny" :bordered="false" style="margin-left: 6px">{{ t.style }}</n-tag>
                <n-text depth="3" style="font-size: 11px; margin-left: 4px">{{ t.score.toFixed(1) }}</n-text>
              </n-radio>
              <n-button size="tiny" quaternary @click.stop="copyText(t.text, '标题 ')">复制</n-button>
            </div>
          </n-radio-group>
          <n-button size="small" style="margin-top: 12px" :disabled="!selectedTitleId || selectedTitleId === job.selected_title_id" @click="saveTitle">
            保存标题
          </n-button>
        </n-card>

        <!-- 封面 -->
        <n-card title="封面（图片库）" size="small" style="margin-bottom: 16px">
          <div style="display: flex; gap: 16px; align-items: center">
            <n-image
              v-if="job.cover_image"
              :src="job.cover_image"
              width="140"
              object-fit="cover"
              style="border-radius: 8px"
            />
            <n-empty v-else description="未设置封面" style="padding: 8px 24px" />
            <n-space vertical size="small">
              <n-space size="small">
                <n-button size="small" type="primary" @click="openCoverPicker">选择封面</n-button>
                <n-button size="small" :disabled="!job.cover_image" @click="insertCoverIntoContent">插入正文</n-button>
                <n-button size="small" ghost :disabled="!job.cover_image" @click="clearCover">清除</n-button>
              </n-space>
              <n-text depth="3" style="font-size: 12px">封面导出时会自动插到正文开头并复制图片文件；去「图片库」可上传管理。</n-text>
            </n-space>
          </div>
        </n-card>

        <!-- 正文 -->
        <n-card v-if="job.article_markdown" style="margin-bottom: 16px">
          <template #header>
            正文
            <n-text depth="3" style="font-size: 12px">（保存后自动导出到 data/articles/）</n-text>
          </template>
          <template #header-extra>
            <n-space size="small">
              <n-button
                v-if="job.generation_mode !== 'faithful'"
                size="small" type="warning" ghost
                :loading="deaiRunning" @click="doDeai"
              >去 AI 味</n-button>
              <n-button size="small" @click="copyText(content, 'Markdown ')">复制 MD</n-button>
              <n-button size="small" type="success" ghost :disabled="!content" @click="copyForWechat">复制到公众号</n-button>
            </n-space>
          </template>
          <n-radio-group v-model:value="viewMode" size="small" style="margin-bottom: 10px">
            <n-radio-button value="split">分屏</n-radio-button>
            <n-radio-button value="edit">编辑</n-radio-button>
            <n-radio-button value="preview">预览</n-radio-button>
          </n-radio-group>
          <div style="display: flex; gap: 12px; align-items: stretch">
            <n-input
              v-if="viewMode !== 'preview'"
              :value="content" @update:value="onContentInput" type="textarea" :rows="20"
              placeholder="左边写 Markdown，右边实时预览公众号效果"
              style="flex: 1; font-family: 'SF Mono', Menlo, monospace; font-size: 13px"
            />
            <iframe
              v-if="viewMode !== 'edit'"
              :srcdoc="previewSrcdoc"
              style="flex: 1; min-height: 460px; height: auto; border: 1px solid #333; border-radius: 8px; background: #fff"
            />
          </div>
          <n-button type="primary" style="margin-top: 12px" @click="saveFinal">保存终稿</n-button>
        </n-card>

        <!-- 段落重写 -->
        <n-card v-if="job.sections.length > 0" title="段落改写" size="small" style="margin-bottom: 16px" collapsible>
          <div v-for="sec in job.sections" :key="sec.id" style="margin-bottom: 12px">
            <n-text strong style="font-size: 13px">{{ sec.title || sec.id }}</n-text>
            <div style="display: flex; gap: 8px; margin-top: 4px">
              <n-input
                v-model:value="rewriteInstructions[sec.id]"
                size="small"
                placeholder="改写指令，例如：这一段更口语化，加一句过渡"
                @keydown.enter="rewrite(sec.id)"
              />
              <n-button size="small" :loading="rewriting === sec.id" @click="rewrite(sec.id)">改写</n-button>
            </div>
          </div>
        </n-card>

        <!-- 配图 -->
        <n-card v-if="job.images.length" title="素材配图" size="small" style="margin-bottom: 16px">
          <n-space>
            <n-image
              v-for="im in job.images"
              :key="im.web_path"
              :src="im.web_path"
              width="140"
              style="border-radius: 8px"
              object-fit="cover"
            />
          </n-space>
        </n-card>

        <!-- 反馈 -->
        <n-card title="反馈（打分 + 评论会作为进化依据）" size="small" style="margin-bottom: 40px">
          <n-rate :count="10" v-model:value="feedbackRating" clearable />
          <n-text depth="3" style="font-size: 12px; margin-left: 8px">10 分制：8 分及以上会作为正面示例参与进化</n-text>
          <n-input v-model:value="feedbackComment" type="textarea" :rows="2" placeholder="哪里好 / 哪里不满意（可选）" style="margin-top: 8px" />
          <n-button style="margin-top: 10px" :disabled="!feedbackRating" @click="submitFeedback">提交反馈</n-button>
        </n-card>

        <!-- 封面选择器 -->
        <n-modal v-model:show="coverPickerVisible" preset="card" title="从图片库选择封面" style="width: 720px">
          <div style="display: flex; gap: 8px; margin-bottom: 12px">
            <n-input
              v-model:value="coverUrl"
              placeholder="粘贴图片地址，例如 https://pbs.twimg.com/media/xxx?format=jpg&name=large"
              @keydown.enter="fetchCoverFromUrl"
            />
            <n-button :loading="fetchingCoverUrl" @click="fetchCoverFromUrl">从地址添加</n-button>
          </div>
          <div v-if="coverTagCloud.length" style="display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; align-items: center">
            <n-text depth="3" style="font-size: 12px">按标签筛：</n-text>
            <n-tag
              v-for="t in coverTagCloud" :key="t.tag"
              size="small"
              checkable
              :checked="coverActiveTag === t.tag"
              @click="toggleCoverTag(t.tag)"
            >
              {{ t.tag }} {{ t.count }}
            </n-tag>
          </div>
          <n-spin :show="libraryLoading">
            <n-empty v-if="!libraryImages.length && !libraryLoading" description="图片库是空的，可粘贴图片地址添加，或去「图片库」上传" />
            <div v-else class="cover-grid">
              <div
                v-for="im in libraryImages" :key="im.id"
                class="cover-item"
                :class="{ selected: pickedCover === im.web_path }"
                @click="pickedCover = im.web_path"
              >
                <n-image :src="im.web_path" width="100%" object-fit="cover" :preview-disabled="true" style="border-radius: 6px" />
                <div class="cover-name" :title="im.filename">{{ im.filename }}</div>
                <div v-if="im.tags.length" class="cover-tags">{{ im.tags.slice(0, 3).join(' · ') }}</div>
                <n-tag v-if="im.used_by?.length" size="tiny" type="success" :bordered="false" style="margin-top: 2px">
                  已用 ×{{ im.used_by.length }}
                </n-tag>
              </div>
            </div>
          </n-spin>
          <template #footer>
            <n-space justify="end">
              <n-button @click="pickedCover = null">清除选择</n-button>
              <n-button type="primary" :disabled="!pickedCover" @click="saveCover">设为封面</n-button>
            </n-space>
          </template>
        </n-modal>
      </template>
    </n-spin>
  </div>
</template>

<style scoped>
.step-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.step-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 12px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  color: rgba(255, 255, 255, 0.45);
  white-space: nowrap;
}
.step-chip.done {
  color: rgba(255, 255, 255, 0.85);
  border-color: rgba(99, 102, 241, 0.45);
  background: rgba(99, 102, 241, 0.12);
}
.step-chip.current {
  color: #a5b4fc;
  border-color: #6366f1;
  background: rgba(99, 102, 241, 0.22);
  font-weight: 600;
}
.step-chip.failed {
  color: #f87171;
  border-color: rgba(248, 113, 113, 0.5);
  background: rgba(248, 113, 113, 0.12);
}
.step-check {
  color: #818cf8;
  font-weight: 700;
}
.step-spin {
  width: 10px;
  height: 10px;
  border: 2px solid rgba(129, 140, 248, 0.35);
  border-top-color: #818cf8;
  border-radius: 50%;
  animation: step-spin 0.8s linear infinite;
}
@keyframes step-spin {
  to { transform: rotate(360deg); }
}
.kd-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 6px;
}
.kd-row {
  display: flex;
  gap: 10px;
  align-items: baseline;
  font-size: 13px;
  padding: 5px 10px;
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.04);
}
.kd-value {
  min-width: 52px;
  font-weight: 700;
  color: #a5b4fc;
  white-space: nowrap;
}
.kd-context {
  color: rgba(255, 255, 255, 0.72);
  line-height: 1.5;
}
.cover-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 10px;
  max-height: 50vh;
  overflow-y: auto;
}
.cover-item {
  border: 2px solid transparent;
  border-radius: 8px;
  padding: 4px;
  cursor: pointer;
}
.cover-item.selected {
  border-color: #6366f1;
  background: rgba(99, 102, 241, 0.12);
}
.cover-name {
  font-size: 11px;
  margin-top: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cover-tags {
  font-size: 10px;
  color: #818cf8;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
