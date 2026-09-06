<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useDialog, useMessage } from 'naive-ui'
import { api } from '../api/client'
import type { CatalogProvider, PromptItem, SettingsView, SettingSpec } from '../api/types'
import { isSecretValue } from '../api/types'
import SecretInput from '../components/SecretInput.vue'

const message = useMessage()
const dialog = useDialog()

const view = ref<SettingsView | null>(null)
const catalog = ref<CatalogProvider | null>(null)
const form = ref<Record<string, string>>({})
const saving = ref(false)

async function load() {
  view.value = await api.get<SettingsView>('/api/v1/settings')
  revealed.value = {}
  const f: Record<string, string> = {}
  for (const spec of view.value.specs) {
    const v = view.value.config[spec.key]
    // secret 控件保持为空，placeholder 显示掩码；其它键回填当前值
    f[spec.key] = spec.type === 'secret' ? '' : typeof v === 'string' ? v : ''
  }
  form.value = f
}

async function loadCatalog() {
  const data = await api.get<{ providers: CatalogProvider[] }>('/api/v1/settings/model-catalog')
  catalog.value = data
}

onMounted(async () => {
  await Promise.all([load(), loadCatalog(), loadPrompts()])
})

// ---- 表单分组 ----
function specsOf(group: string): SettingSpec[] {
  return view.value?.specs.filter((s) => s.group === group) ?? []
}

async function save() {
  saving.value = true
  try {
    await api.post('/api/v1/settings', { config: form.value })
    message.success('配置已保存并立即生效')
    await load()
  } finally {
    saving.value = false
  }
}

async function resetGroup(group: string) {
  dialog.warning({
    title: '恢复默认',
    content: '该分组下已保存的配置将被清空并回退到 .env 默认值，确定？',
    positiveText: '恢复默认',
    negativeText: '取消',
    onPositiveClick: async () => {
      await api.post(`/api/v1/settings/reset?group=${group}`)
      message.success('已恢复 .env 默认值')
      await load()
    },
  })
}

async function test(target: 'llm' | 'embedding') {
  message.info('测试中…')
  const r = await api.post<{ ok: boolean; message?: string; detail?: string; latency_ms?: number; error?: string }>(
    '/api/v1/settings/test',
    { target, config: form.value },
  )
  if (r.ok) {
    message.success(`连接成功 ${r.detail ?? ''} ${r.latency_ms ? `(${r.latency_ms}ms)` : ''}`)
  } else {
    message.error(r.error ?? '连接失败')
  }
}

// ---- 服务商预设 ----
const providerOptions = computed(
  () => catalog.value?.providers.map((p) => ({ label: p.name, value: p.key })) ?? [],
)

// 按当前 Base URL 反向识别服务商，让下拉框回显当前用的是谁
function detectProviderKey(baseUrl?: string): string | null {
  const url = (baseUrl || '').trim().replace(/\/+$/, '')
  if (!url) return null
  const hit = catalog.value?.providers.find((p) =>
    p.base_urls.some((b) => b.url.replace(/\/+$/, '') === url),
  )
  return hit?.key ?? null
}

const llmPresetKey = computed(() => detectProviderKey(form.value['LLM_BASE_URL']))
const embeddingPresetKey = computed(() => detectProviderKey(form.value['EMBEDDING_BASE_URL']))

function presetPlaceholder(kind: 'llm' | 'embedding'): string {
  const key = kind === 'llm' ? llmPresetKey.value : embeddingPresetKey.value
  if (key) return ''
  const provider = form.value[kind === 'llm' ? 'LLM_PROVIDER' : 'EMBEDDING_PROVIDER']
  return provider === 'mock' ? 'mock（无需预设）' : '自定义服务商（未匹配预设）'
}

function applyPreset(providerKey: string | null, kind: 'llm' | 'embedding') {
  if (!providerKey) return
  const provider = catalog.value?.providers.find((p) => p.key === providerKey)
  if (!provider) return
  const base = provider.base_urls[0]?.url ?? ''
  const models = kind === 'llm' ? provider.chat_models : provider.embedding_models
  form.value[`${kind === 'llm' ? 'LLM' : 'EMBEDDING'}_BASE_URL`] = base
  if (models.length) {
    form.value[`${kind === 'llm' ? 'LLM' : 'EMBEDDING'}_MODEL`] = models[0].id
  }
}

const modelOptions = computed(() => catalog.value?.providers.flatMap((p) => p.chat_models.map((m) => ({ label: m.id, value: m.id }))) ?? [])
void modelOptions

// ---- 密钥明文查看 ----
const revealed = ref<Record<string, boolean>>({})

async function toggleReveal(key: string) {
  if (revealed.value[key]) {
    revealed.value[key] = false
    form.value[key] = '' // 恢复「留空则不修改」语义
    return
  }
  const d = await api.get<{ value: string }>(`/api/v1/settings/reveal/${key}`)
  form.value[key] = d.value // 填入明文；此时保存等于原值回写，无害
  revealed.value[key] = true
}

function secretPlaceholder(spec: SettingSpec): string {
  const v = view.value?.config[spec.key]
  if (isSecretValue(v)) {
    return v.configured ? `已配置 ${v.masked}（留空则不修改）` : '未配置'
  }
  return spec.placeholder || '未配置'
}

// ---- Prompt 模板编辑 ----
const prompts = ref<PromptItem[]>([])
const selectedPrompt = ref<string | null>('article')
const selectedScope = ref<string | null>('')
const promptContent = ref('')
const promptLoading = ref(false)

async function loadPrompts() {
  const data = await api.get<{ items: PromptItem[] }>('/api/v1/settings/prompts')
  prompts.value = data.items
  if (selectedPrompt.value && !prompts.value.some((p) => p.name === selectedPrompt.value)) {
    selectedPrompt.value = prompts.value[0]?.name ?? null
  }
  const scopes = scopeOptions.value
  if (!scopes.some((s) => s.value === selectedScope.value)) {
    selectedScope.value = scopes[0]?.value ?? ''
  }
  await loadPromptContent()
}

const selectedPromptItem = computed(() => prompts.value.find((p) => p.name === selectedPrompt.value) ?? null)
const scopeOptions = computed(() => selectedPromptItem.value?.files.map((f) => ({ label: f.scope_label, value: f.scope })) ?? [])

async function loadPromptContent() {
  if (!selectedPrompt.value) return
  promptLoading.value = true
  try {
    const qs = selectedScope.value ? `?scope=${selectedScope.value}` : ''
    const data = await api.get<{ content: string }>(`/api/v1/settings/prompts/${selectedPrompt.value}${qs}`)
    promptContent.value = data.content
  } finally {
    promptLoading.value = false
  }
}

async function savePrompt() {
  if (!selectedPrompt.value) return
  const qs = selectedScope.value ? `?scope=${selectedScope.value}` : ''
  await api.put(`/api/v1/settings/prompts/${selectedPrompt.value}${qs}`, { content: promptContent.value })
  message.success('模板已保存，下一次生成即生效')
  await loadPrompts()
}
</script>

<template>
  <div style="max-width: 900px; margin: 0 auto">
    <template v-if="view">
      <!-- ==================== AI 服务 ==================== -->
      <n-card title="AI 服务" size="small" style="margin-bottom: 16px">
        <template #header-extra>
          <n-space size="small">
            <n-button size="small" @click="test('llm')">测试 LLM</n-button>
            <n-button size="small" @click="test('embedding')">测试 Embedding</n-button>
          </n-space>
        </template>
        <n-grid :cols="24" :x-gap="12">
          <n-form-item-gi :span="8" label="服务商预设（选自动填 URL/模型）">
            <n-select :value="llmPresetKey" :options="providerOptions" clearable :placeholder="presetPlaceholder('llm')" @update:value="(k: string | null) => applyPreset(k, 'llm')" />
          </n-form-item-gi>
          <n-gi :span="16" />
          <n-form-item-gi v-for="spec in specsOf('ai').filter((s) => s.key.startsWith('LLM_'))" :key="spec.key" :span="12" :label="spec.label">
            <n-select v-if="spec.type === 'select'" v-model:value="form[spec.key]" :options="spec.options.map((o) => ({ label: o, value: o }))" />
            <secret-input
              v-else-if="spec.type === 'secret'"
              :value="form[spec.key]" :placeholder="secretPlaceholder(spec)" :revealed="!!revealed[spec.key]"
              @update:value="(v: string) => (form[spec.key] = v)" @toggle="toggleReveal(spec.key)"
            />
            <n-input v-else v-model:value="form[spec.key]" :placeholder="spec.placeholder" />
          </n-form-item-gi>
          <n-gi :span="24"><n-divider style="margin: 4px 0" /></n-gi>
          <n-form-item-gi :span="8" label="Embedding 服务商预设">
            <n-select :value="embeddingPresetKey" :options="providerOptions" clearable :placeholder="presetPlaceholder('embedding')" @update:value="(k: string | null) => applyPreset(k, 'embedding')" />
          </n-form-item-gi>
          <n-gi :span="16" />
          <n-form-item-gi v-for="spec in specsOf('ai').filter((s) => s.key.startsWith('EMBEDDING_'))" :key="spec.key" :span="12" :label="spec.label">
            <n-select v-if="spec.type === 'select'" v-model:value="form[spec.key]" :options="spec.options.map((o) => ({ label: o, value: o }))" />
            <secret-input
              v-else-if="spec.type === 'secret'"
              :value="form[spec.key]" :placeholder="secretPlaceholder(spec)" :revealed="!!revealed[spec.key]"
              @update:value="(v: string) => (form[spec.key] = v)" @toggle="toggleReveal(spec.key)"
            />
            <n-input v-else v-model:value="form[spec.key]" :placeholder="spec.placeholder" />
          </n-form-item-gi>
        </n-grid>
      </n-card>

      <!-- ==================== 抓取 / 生成与品牌 ==================== -->
      <n-card v-for="group in ['fetch', 'generate']" :key="group" :title="view.groups[group]" size="small" style="margin-bottom: 16px">
        <template #header-extra>
          <n-button size="small" quaternary @click="resetGroup(group)">恢复默认</n-button>
        </template>
        <n-grid :cols="24" :x-gap="12">
          <n-form-item-gi v-for="spec in specsOf(group)" :key="spec.key" :span="spec.key === 'WECHAT_FOOTER' || spec.key === 'ARTICLE_OUTPUT_DIR' ? 16 : 12" :label="spec.label">
            <n-select v-if="spec.type === 'select'" v-model:value="form[spec.key]" :options="spec.options.map((o) => ({ label: o, value: o }))" />
            <n-switch v-else-if="spec.type === 'bool'" v-model:value="form[spec.key]" checked-value="true" unchecked-value="false" />
            <secret-input
              v-else-if="spec.type === 'secret'"
              :value="form[spec.key]" :placeholder="secretPlaceholder(spec)" :revealed="!!revealed[spec.key]"
              @update:value="(v: string) => (form[spec.key] = v)" @toggle="toggleReveal(spec.key)"
            />
            <n-input v-else v-model:value="form[spec.key]" :placeholder="spec.placeholder" />
          </n-form-item-gi>
        </n-grid>
      </n-card>

      <n-button type="primary" size="large" block :loading="saving" @click="save">保存全部配置</n-button>

      <!-- ==================== Prompt 模板 ==================== -->
      <n-card title="Prompt 模板（.j2 文件，改完即生效）" size="small" style="margin: 24px 0 40px">
        <n-space align="center" style="margin-bottom: 12px">
          <n-select v-model:value="selectedPrompt" :options="prompts.map((p) => ({ label: p.name, value: p.name }))" style="width: 200px" @update:value="loadPromptContent" />
          <n-select v-model:value="selectedScope" :options="scopeOptions" style="width: 160px" @update:value="loadPromptContent" />
          <n-text depth="3" style="font-size: 12px">{{ selectedPromptItem?.purpose }}</n-text>
        </n-space>
        <n-input
          v-model:value="promptContent"
          type="textarea"
          :rows="16"
          style="font-family: 'SF Mono', Menlo, monospace; font-size: 13px"
        />
        <n-button type="primary" style="margin-top: 10px" @click="savePrompt">保存模板</n-button>
      </n-card>
    </template>
  </div>
</template>
