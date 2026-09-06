<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useDialog, useMessage } from 'naive-ui'
import { api } from '../api/client'
import type { ImageAsset, ImageTagCount } from '../api/types'

const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const images = ref<ImageAsset[]>([])
const total = ref(0)
const loading = ref(false)
const page = ref(1)
const pageSize = ref(24)
const uploading = ref(false)
const imageUrl = ref('')
const fetchingUrl = ref(false)
const uploadTags = ref('')

// ---- 标签筛选 ----
const tagCloud = ref<ImageTagCount[]>([])
const activeTag = ref<string | null>(null)

async function loadTags() {
  const data = await api.get<{ items: ImageTagCount[] }>('/api/v1/images/tags')
  tagCloud.value = data.items
  if (activeTag.value && !tagCloud.value.some((t) => t.tag === activeTag.value)) {
    activeTag.value = null
  }
}

async function load() {
  loading.value = true
  try {
    const qs = new URLSearchParams({
      limit: String(pageSize.value),
      offset: String((page.value - 1) * pageSize.value),
    })
    if (activeTag.value) qs.set('tag', activeTag.value)
    const data = await api.get<{ items: ImageAsset[]; total: number }>(`/api/v1/images?${qs}`)
    images.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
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

async function reload() {
  await Promise.all([load(), loadTags()])
}

function toggleTag(tag: string) {
  activeTag.value = activeTag.value === tag ? null : tag
  page.value = 1
  load()
}

async function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const files = input.files
  if (!files || files.length === 0) return
  uploading.value = true
  try {
    for (const f of Array.from(files)) {
      const form = new FormData()
      form.append('file', f, f.name)
      if (uploadTags.value.trim()) form.append('tags', uploadTags.value.trim())
      await api.upload<ImageAsset>('/api/v1/images/upload', form)
    }
    message.success(`已上传 ${files.length} 张图片`)
    page.value = 1
    await reload()
  } finally {
    uploading.value = false
    input.value = ''
  }
}

async function removeImage(im: ImageAsset) {
  const users = (im.used_by || []).map((u) => `《${u.title}》(任务 #${u.job_id})`).join('、')
  dialog.error({
    title: '删除图片',
    content: users
      ? `「${im.filename}」正被 ${users} 用作封面，删除后这些任务的封面将自动解绑，确定？`
      : `「${im.filename}」将从图片库删除，已用它做封面的文章导出不受影响（文件已复制），确定？`,
    positiveText: '删除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await api.del(`/api/v1/images/${im.id}`)
      message.success('图片已删除')
      await reload()
    },
  })
}

async function fetchFromUrl() {
  const url = imageUrl.value.trim()
  if (!url) {
    message.warning('请先粘贴图片地址')
    return
  }
  fetchingUrl.value = true
  try {
    await api.post<ImageAsset>('/api/v1/images/from-url', {
      url,
      tags: uploadTags.value.split(/[,，、\s]+/).filter(Boolean),
    })
    message.success('图片已从地址添加到图片库')
    imageUrl.value = ''
    page.value = 1
    await reload()
  } finally {
    fetchingUrl.value = false
  }
}

async function saveTags(im: ImageAsset, tags: string[]) {
  const updated = await api.put<ImageAsset>(`/api/v1/images/${im.id}/tags`, { tags })
  im.tags = updated.tags
  message.success('标签已保存')
  await loadTags()
}

async function copyMarkdown(im: ImageAsset) {
  await navigator.clipboard.writeText(`![${im.filename}](${im.web_path})`)
  message.success('Markdown 图片引用已复制')
}

function fmtSize(n: number): string {
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`
  if (n >= 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${n} B`
}

onMounted(reload)
</script>

<template>
  <div style="max-width: 1100px; margin: 0 auto">
    <n-card title="图片库" style="margin-bottom: 20px">
      <template #header-extra>
        <label style="cursor: pointer">
          <input type="file" accept="image/*" multiple style="display: none" @change="onFileChange" />
          <n-button type="primary" size="small" :loading="uploading">上传图片</n-button>
        </label>
      </template>
      <n-text depth="3" style="font-size: 13px">
        共 {{ total }} 张。上传后可在文章详情页选为封面，或复制 Markdown 引用插入正文。
        支持 jpg / png / gif / webp / bmp / svg。
      </n-text>
      <div style="display: flex; gap: 8px; margin-top: 12px">
        <n-input
          v-model:value="imageUrl"
          placeholder="粘贴图片地址，例如 https://pbs.twimg.com/media/xxx?format=jpg&name=large"
          @keydown.enter="fetchFromUrl"
        />
        <n-button :loading="fetchingUrl" @click="fetchFromUrl">从地址添加</n-button>
      </div>
      <div style="display: flex; gap: 8px; margin-top: 8px; align-items: center">
        <n-input v-model:value="uploadTags" placeholder="新图片标签，逗号分隔（可选，例如：封面,科技）" style="max-width: 400px" />
      </div>
      <div v-if="tagCloud.length" style="display: flex; gap: 6px; flex-wrap: wrap; margin-top: 12px; align-items: center">
        <n-text depth="3" style="font-size: 12px">按标签筛：</n-text>
        <n-tag
          v-for="t in tagCloud" :key="t.tag"
          size="small"
          checkable
          :checked="activeTag === t.tag"
          @click="toggleTag(t.tag)"
        >
          {{ t.tag }} {{ t.count }}
        </n-tag>
      </div>
    </n-card>

    <n-spin :show="loading">
      <n-empty v-if="!images.length && !loading" :description="activeTag ? `没有打「${activeTag}」标签的图片` : '图片库是空的，点击右上角上传第一张封面图'" />
      <div v-else class="img-grid">
        <n-card v-for="im in images" :key="im.id" size="small" class="img-card">
          <n-image :src="im.web_path" width="100%" :preview-src="im.web_path" object-fit="cover" style="border-radius: 8px" />
          <div class="img-name" :title="im.filename">{{ im.filename }}</div>
          <n-text depth="3" style="font-size: 11px">{{ fmtSize(im.size_bytes) }}</n-text>
          <div v-if="im.used_by?.length" class="used-block">
            <n-tag size="tiny" type="success" :bordered="false">已用作封面 ×{{ im.used_by.length }}</n-tag>
            <div v-for="u in im.used_by" :key="u.job_id" class="used-row">
              <n-button text size="tiny" type="primary" @click="router.push(`/jobs/${u.job_id}`)">
                《{{ u.title }}》#{{ u.job_id }}
              </n-button>
            </div>
          </div>
          <n-dynamic-tags
            size="small"
            :value="im.tags"
            :max="10"
            style="margin-top: 6px"
            @update:value="(tags: string[]) => saveTags(im, tags)"
          />
          <div class="img-actions">
            <n-button size="tiny" @click="copyMarkdown(im)">复制引用</n-button>
            <n-button size="tiny" type="error" ghost @click="removeImage(im)">删除</n-button>
          </div>
        </n-card>
      </div>
      <div style="display: flex; justify-content: flex-end; margin-top: 12px">
        <n-pagination
          v-model:page="page"
          v-model:page-size="pageSize"
          :item-count="total"
          :page-sizes="[12, 24, 48, 96]"
          show-size-picker
          size="small"
          @update:page="onPageChange"
          @update:page-size="onPageSizeChange"
        />
      </div>
    </n-spin>
  </div>
</template>

<style scoped>
.img-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 12px;
}
.img-card :deep(.n-card__content) {
  padding: 10px;
}
.img-name {
  font-size: 12px;
  margin-top: 6px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.img-actions {
  display: flex;
  gap: 6px;
  margin-top: 8px;
}
.used-block {
  margin-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  align-items: flex-start;
}
.used-row :deep(.n-button) {
  font-size: 11px;
  max-width: 100%;
}
.used-row :deep(.n-button__content) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  display: block;
}
</style>
