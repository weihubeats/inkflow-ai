<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useDialog, useMessage } from 'naive-ui'
import { api } from '../api/client'
import type { AiMediaItem } from '../api/types'
import { fmtTime } from '../utils/ui'

const message = useMessage()
const dialog = useDialog()

const items = ref<AiMediaItem[]>([])
const total = ref(0)
const loading = ref(false)
const kind = ref<string | null>(null)
const keyword = ref('')
const page = ref(1)
const pageSize = ref(12)
// 已展开完整提示词的卡片 id
const expandedIds = ref<Set<number>>(new Set())
const CLAMP_THRESHOLD = 100

function isExpanded(id: number): boolean {
  return expandedIds.value.has(id)
}

function toggleExpand(id: number) {
  if (expandedIds.value.has(id)) expandedIds.value.delete(id)
  else expandedIds.value.add(id)
}

function needsToggle(prompt: string): boolean {
  return (prompt || '').length > CLAMP_THRESHOLD
}

async function load() {
  loading.value = true
  try {
    const qs = new URLSearchParams({
      limit: String(pageSize.value),
      offset: String((page.value - 1) * pageSize.value),
    })
    if (kind.value) qs.set('kind', kind.value)
    if (keyword.value.trim()) qs.set('q', keyword.value.trim())
    const data = await api.get<{ items: AiMediaItem[]; total: number }>(`/api/v1/ai-media?${qs}`)
    items.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function onKindChange(k: string | null) {
  kind.value = k || null
  page.value = 1
  load()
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

// ---- 上传（文件 + 提示词必填） ----
const uploadVisible = ref(false)
const uploadFile = ref<File | null>(null)
const uploadPrompt = ref('')
const uploadModel = ref('')
const uploading = ref(false)
const dragOver = ref(false)
const previewUrl = ref('')

const ALLOWED_EXT = ['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'svg', 'mp4', 'webm', 'mov', 'm4v']

function isValidMediaFile(f: File): boolean {
  const ext = (f.name.split('.').pop() || '').toLowerCase()
  return ALLOWED_EXT.includes(ext)
}

function pickFile(f: File | null | undefined) {
  if (!f) return
  if (!isValidMediaFile(f)) {
    message.error(`不支持的文件格式，仅支持 ${ALLOWED_EXT.join(' / ')}`)
    return
  }
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  uploadFile.value = f
  previewUrl.value = URL.createObjectURL(f)
}

function onUploadFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  pickFile(input.files?.[0])
  input.value = ''
}

function onDropFile(e: DragEvent) {
  e.preventDefault()
  dragOver.value = false
  pickFile(e.dataTransfer?.files?.[0])
}

function clearUploadFile() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
  uploadFile.value = null
}

function resetUploadForm() {
  clearUploadFile()
  uploadPrompt.value = ''
  uploadModel.value = ''
}

const canSubmitUpload = computed(
  () => !!uploadFile.value && !!uploadPrompt.value.trim() && !uploading.value,
)

async function doUpload() {
  if (!uploadFile.value) {
    message.warning('请选择图片或视频文件（必填）')
    return
  }
  if (!uploadPrompt.value.trim()) {
    message.warning('请填写提示词（必填）')
    return
  }
  uploading.value = true
  try {
    const form = new FormData()
    form.append('file', uploadFile.value, uploadFile.value.name)
    form.append('prompt', uploadPrompt.value.trim())
    form.append('model', uploadModel.value.trim())
    await api.upload<AiMediaItem>('/api/v1/ai-media/upload', form)
    message.success('已加入 AI 媒体库')
    uploadVisible.value = false
    resetUploadForm()
    page.value = 1
    await load()
  } finally {
    uploading.value = false
  }
}

// ---- 地址抓取 ----
const mediaUrl = ref('')
const fetchingUrl = ref(false)

async function fetchFromUrl() {
  const url = mediaUrl.value.trim()
  if (!url) {
    message.warning('请先粘贴图片/视频地址')
    return
  }
  if (!uploadPrompt.value.trim()) {
    message.warning('请先填写提示词（必填）')
    return
  }
  fetchingUrl.value = true
  try {
    await api.post<AiMediaItem>('/api/v1/ai-media/from-url', {
      url,
      prompt: uploadPrompt.value.trim(),
      model: uploadModel.value.trim(),
    })
    message.success('已从地址添加到 AI 媒体库')
    mediaUrl.value = ''
    page.value = 1
    await load()
  } finally {
    fetchingUrl.value = false
  }
}

// ---- 编辑 / 删除 ----
const editVisible = ref(false)
const editing = ref<AiMediaItem | null>(null)
const editPrompt = ref('')
const editModel = ref('')

function openEdit(m: AiMediaItem) {
  editing.value = m
  editPrompt.value = m.prompt || ''
  editModel.value = m.model || ''
  editVisible.value = true
}

async function saveEdit() {
  if (!editing.value) return
  const updated = await api.put<AiMediaItem>(`/api/v1/ai-media/${editing.value.id}`, {
    prompt: editPrompt.value,
    model: editModel.value,
  })
  editing.value.prompt = updated.prompt
  editing.value.model = updated.model
  editVisible.value = false
  message.success('提示词已更新')
}

function removeMedia(m: AiMediaItem) {
  dialog.error({
    title: m.kind === 'video' ? '删除视频' : '删除图片',
    content: `「${m.filename}」及对应文件将被删除，确定？`,
    positiveText: '删除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await api.del(`/api/v1/ai-media/${m.id}`)
      message.success('已删除')
      await load()
    },
  })
}

async function copyPrompt(m: AiMediaItem) {
  if (!m.prompt) {
    message.warning('这条媒体没有记录提示词')
    return
  }
  await navigator.clipboard.writeText(m.prompt)
  message.success('提示词已复制')
}

function fmtSize(n: number): string {
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`
  if (n >= 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${n} B`
}

onMounted(load)
</script>

<template>
  <div style="max-width: 1100px; margin: 0 auto">
    <n-card title="AI 媒体库" style="margin-bottom: 20px">
      <template #header-extra>
        <n-button type="primary" size="small" @click="uploadVisible = true">添加媒体</n-button>
      </template>
      <n-text depth="3" style="font-size: 13px">
        共 {{ total }} 条。管理 AI 生图/生视频的提示词与效果文件，提示词可一键复制复用。
        支持 jpg / png / gif / webp / bmp / svg / mp4 / webm / mov。
      </n-text>
      <div style="display: flex; gap: 8px; margin-top: 12px">
        <n-input
          v-model:value="mediaUrl"
          placeholder="粘贴图片/视频地址回车抓取（下方提示词/模型框会一并保存）"
          @keydown.enter="fetchFromUrl"
        />
        <n-button :loading="fetchingUrl" @click="fetchFromUrl">从地址添加</n-button>
      </div>
      <div style="display: flex; gap: 8px; margin-top: 8px">
        <n-input v-model:value="uploadPrompt" placeholder="提示词 *必填，上传/抓取时一并保存" />
        <n-input v-model:value="uploadModel" placeholder="模型（可选，如 flux/sora）" style="max-width: 220px" />
      </div>
      <div style="display: flex; gap: 8px; margin-top: 12px; align-items: center">
        <n-radio-group :value="kind" @update:value="onKindChange">
          <n-radio-button :value="null">全部</n-radio-button>
          <n-radio-button value="image">图片</n-radio-button>
          <n-radio-button value="video">视频</n-radio-button>
        </n-radio-group>
        <n-input
          v-model:value="keyword"
          size="small"
          placeholder="搜索提示词/文件名"
          style="max-width: 240px; margin-left: auto"
          clearable
          @keydown.enter="onSearch"
          @clear="onSearch"
        />
        <n-button size="small" @click="onSearch">搜索</n-button>
      </div>
    </n-card>

    <n-spin :show="loading">
      <n-empty v-if="!items.length && !loading" description="还没有 AI 媒体，点右上角添加第一条" />
      <div v-else class="media-grid">
        <n-card v-for="m in items" :key="m.id" size="small" class="media-card">
          <n-image
            v-if="m.kind === 'image'"
            :src="m.web_path"
            width="100%"
            :preview-src="m.web_path"
            object-fit="cover"
            style="border-radius: 8px"
          />
          <video
            v-else
            :src="m.web_path"
            controls
            preload="metadata"
            style="width: 100%; border-radius: 8px; background: #000"
          />
          <div class="media-name" :title="m.filename">
            <n-tag size="tiny" :bordered="false" :type="m.kind === 'video' ? 'warning' : 'info'">
              {{ m.kind === 'video' ? '视频' : '图片' }}
            </n-tag>
            <span class="name">{{ m.filename }}</span>
          </div>
          <n-text v-if="m.model" depth="3" class="model">模型：{{ m.model }}</n-text>
          <template v-if="m.prompt">
            <p class="prompt" :class="{ expanded: isExpanded(m.id) }" :title="m.prompt">{{ m.prompt }}</p>
            <n-button
              v-if="needsToggle(m.prompt)"
              text size="tiny" type="primary"
              style="margin-bottom: 4px"
              @click="toggleExpand(m.id)"
            >
              {{ isExpanded(m.id) ? '收起 ▲' : '展开全文 ▼' }}
            </n-button>
          </template>
          <n-text v-else depth="3" style="font-size: 11px">（未记录提示词）</n-text>
          <n-text depth="3" class="meta">{{ fmtSize(m.size_bytes) }} · {{ fmtTime(m.created_at || '') }}</n-text>
          <div class="media-actions">
            <n-button size="tiny" @click="copyPrompt(m)">复制提示词</n-button>
            <n-button size="tiny" @click="openEdit(m)">编辑</n-button>
            <n-button size="tiny" type="error" ghost @click="removeMedia(m)">删除</n-button>
          </div>
        </n-card>
      </div>
      <div style="display: flex; justify-content: flex-end; margin-top: 12px">
        <n-pagination
          v-model:page="page"
          v-model:page-size="pageSize"
          :item-count="total"
          :page-sizes="[12, 24, 48]"
          show-size-picker
          size="small"
          @update:page="onPageChange"
          @update:page-size="onPageSizeChange"
        />
      </div>
    </n-spin>

    <!-- 上传 -->
    <n-modal v-model:show="uploadVisible" preset="card" title="添加 AI 媒体" style="width: 560px" @after-leave="resetUploadForm">
      <n-space vertical size="medium" style="width: 100%">
        <div>
          <div class="req-label">效果文件 <span class="req">*</span></div>
          <div
            class="drop-zone"
            :class="{ over: dragOver, filled: !!uploadFile }"
            @click="($refs.fileInput as HTMLInputElement)?.click()"
            @dragover.prevent="dragOver = true"
            @dragleave="dragOver = false"
            @drop="onDropFile"
          >
            <input
              ref="fileInput"
              type="file"
              accept="image/*,video/*"
              style="display: none"
              @change="onUploadFileChange"
            />
            <template v-if="!uploadFile">
              <div class="drop-hint">点击选择或拖拽文件到这里</div>
              <div class="drop-sub">图片 jpg / png / gif / webp / bmp / svg；视频 mp4 / webm / mov</div>
            </template>
            <template v-else>
              <img
                v-if="previewUrl && !uploadFile.type.startsWith('video')"
                :src="previewUrl"
                class="drop-preview"
              />
              <video
                v-else-if="previewUrl"
                :src="previewUrl"
                class="drop-preview"
                preload="metadata"
                muted
              />
              <div class="drop-file">
                <span class="drop-name" :title="uploadFile.name">{{ uploadFile.name }}</span>
                <span class="drop-size">{{ fmtSize(uploadFile.size) }}</span>
                <n-button size="tiny" type="error" ghost @click.stop="clearUploadFile">重选</n-button>
              </div>
            </template>
          </div>
        </div>
        <div>
          <div class="req-label">提示词 <span class="req">*</span></div>
          <n-input
            v-model:value="uploadPrompt"
            type="textarea"
            :rows="5"
            placeholder="生成这条媒体用的完整 prompt（必填，可直接粘贴）"
          />
        </div>
        <div>
          <div class="req-label">模型</div>
          <n-input v-model:value="uploadModel" placeholder="可选，如 flux / sora / midjourney" />
        </div>
      </n-space>
      <template #footer>
        <n-space justify="end">
          <n-button @click="uploadVisible = false">取消</n-button>
          <n-button type="primary" :loading="uploading" :disabled="!canSubmitUpload" @click="doUpload">保存</n-button>
        </n-space>
      </template>
    </n-modal>

    <!-- 编辑提示词 -->
    <n-modal v-model:show="editVisible" preset="card" title="编辑提示词" style="width: 520px">
      <n-space vertical size="medium" style="width: 100%">
        <n-input v-model:value="editPrompt" type="textarea" :rows="5" placeholder="提示词" />
        <n-input v-model:value="editModel" placeholder="模型（可选）" />
      </n-space>
      <template #footer>
        <n-space justify="end">
          <n-button @click="editVisible = false">取消</n-button>
          <n-button type="primary" @click="saveEdit">保存</n-button>
        </n-space>
      </template>
    </n-modal>
  </div>
</template>

<style scoped>
.media-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 12px;
}
.media-card :deep(.n-card__content) {
  padding: 10px;
}
.media-name {
  display: flex;
  gap: 6px;
  align-items: center;
  margin-top: 6px;
}
.media-name .name {
  font-size: 12px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.model {
  font-size: 11px;
  display: block;
  margin-top: 2px;
}
.prompt {
  font-size: 12px;
  line-height: 1.6;
  margin: 6px 0;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  color: rgba(255, 255, 255, 0.82);
  white-space: pre-wrap;
  word-break: break-word;
}
.prompt.expanded {
  display: block;
  max-height: 260px;
  overflow-y: auto;
  padding-right: 4px;
}
.meta {
  font-size: 11px;
}
.media-actions {
  display: flex;
  gap: 6px;
  margin-top: 8px;
}
.req-label {
  font-size: 12px;
  margin-bottom: 6px;
  color: rgba(255, 255, 255, 0.82);
}
.req-label .req {
  color: #f87171;
}
.drop-zone {
  border: 1px dashed rgba(255, 255, 255, 0.25);
  border-radius: 8px;
  padding: 20px;
  text-align: center;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}
.drop-zone:hover,
.drop-zone.over {
  border-color: #6366f1;
  background: rgba(99, 102, 241, 0.08);
}
.drop-zone.filled {
  cursor: default;
}
.drop-hint {
  font-size: 13px;
  color: rgba(255, 255, 255, 0.82);
}
.drop-sub {
  font-size: 11px;
  color: rgba(255, 255, 255, 0.4);
  margin-top: 4px;
}
.drop-preview {
  max-width: 100%;
  max-height: 220px;
  border-radius: 6px;
  background: #000;
}
.drop-file {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: center;
  margin-top: 8px;
  font-size: 12px;
}
.drop-file .drop-name {
  max-width: 260px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.drop-file .drop-size {
  color: rgba(255, 255, 255, 0.45);
}
</style>
