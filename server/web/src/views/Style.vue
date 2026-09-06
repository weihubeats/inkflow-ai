<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useDialog, useMessage } from 'naive-ui'
import { api } from '../api/client'
import type { CorpusItem, EvolutionRunItem, ExtractProposal, StyleRuleItem } from '../api/types'
import { useMetaStore } from '../store/meta'
import { fmtTime } from '../utils/ui'

const message = useMessage()
const dialog = useDialog()
const meta = useMetaStore()

// ---- 规则 ----
const rules = ref<StyleRuleItem[]>([])
const rulesTotal = ref(0)
const rulesLoading = ref(false)
const newRule = ref('')
const newRuleCategory = ref<string | null>(null)
const ruleFilter = ref<string | null>(null)
const rulesPage = ref(1)
const rulesPageSize = ref(10)

async function loadRules() {
  rulesLoading.value = true
  try {
    const qs = new URLSearchParams({
      limit: String(rulesPageSize.value),
      offset: String((rulesPage.value - 1) * rulesPageSize.value),
    })
    if (ruleFilter.value) qs.set('category', ruleFilter.value)
    const data = await api.get<{ items: StyleRuleItem[]; total: number }>(`/api/v1/style/rules?${qs}`)
    rules.value = data.items
    rulesTotal.value = data.total
  } finally {
    rulesLoading.value = false
  }
}

function onRuleFilterChange() {
  rulesPage.value = 1
  loadRules()
}

function onRulesPageChange(p: number) {
  rulesPage.value = p
  loadRules()
}

function onRulesPageSizeChange(ps: number) {
  rulesPageSize.value = ps
  rulesPage.value = 1
  loadRules()
}

async function addRule() {
  if (!newRule.value.trim()) {
    message.warning('请输入规则内容')
    return
  }
  await api.post('/api/v1/style/rules', { rule: newRule.value.trim(), category: newRuleCategory.value || undefined })
  newRule.value = ''
  rulesPage.value = 1
  await loadRules()
}

async function toggleRule(rule: StyleRuleItem) {
  await api.patch(`/api/v1/style/rules/${rule.id}`, { enabled: !rule.enabled })
  rule.enabled = !rule.enabled
}

async function deleteRule(rule: StyleRuleItem) {
  dialog.error({
    title: '删除风格规则',
    content: `「${rule.rule.slice(0, 60)}${rule.rule.length > 60 ? '…' : ''}」将被删除，之后生成不再使用它，确定？`,
    positiveText: '删除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await api.del(`/api/v1/style/rules/${rule.id}`)
      message.success('规则已删除')
      rulesPage.value = 1
      await loadRules()
    },
  })
}

// ---- 语料库 ----
const corpus = ref<CorpusItem[]>([])
const corpusTotal = ref(0)
const corpusLoading = ref(false)
const importDir = ref('')
const importing = ref(false)
const corpusPage = ref(1)
const corpusPageSize = ref(10)

async function loadCorpus() {
  corpusLoading.value = true
  try {
    const qs = new URLSearchParams({
      limit: String(corpusPageSize.value),
      offset: String((corpusPage.value - 1) * corpusPageSize.value),
    })
    const data = await api.get<{ items: CorpusItem[]; total: number }>(`/api/v1/style/corpus?${qs}`)
    corpus.value = data.items
    corpusTotal.value = data.total
  } finally {
    corpusLoading.value = false
  }
}

function onCorpusPageChange(p: number) {
  corpusPage.value = p
  loadCorpus()
}

function onCorpusPageSizeChange(ps: number) {
  corpusPageSize.value = ps
  corpusPage.value = 1
  loadCorpus()
}

async function importCorpus() {
  if (!importDir.value.trim()) {
    message.warning('请输入包含 Markdown 文章的目录路径')
    return
  }
  importing.value = true
  try {
    const r = await api.post<{ imported: number }>('/api/v1/style/corpus/import', { directory: importDir.value.trim() })
    message.success(`导入完成，共处理 ${r.imported} 篇`)
    corpusPage.value = 1
    await loadCorpus()
  } finally {
    importing.value = false
  }
}

async function reclassify() {
  corpusLoading.value = true
  try {
    const r = await api.post<{ classified: number }>('/api/v1/style/corpus/reclassify')
    message.success(`已重新分类 ${r.classified} 篇`)
    await loadCorpus()
  } finally {
    corpusLoading.value = false
  }
}

// ---- 进化 ----
const runs = ref<EvolutionRunItem[]>([])
const runsTotal = ref(0)
const evolving = ref(false)
const runsPage = ref(1)
const runsPageSize = ref(10)

async function loadRuns() {
  const qs = new URLSearchParams({
    limit: String(runsPageSize.value),
    offset: String((runsPage.value - 1) * runsPageSize.value),
  })
  const data = await api.get<{ items: EvolutionRunItem[]; total: number }>(`/api/v1/style/evolution?${qs}`)
  runs.value = data.items
  runsTotal.value = data.total
}

function onRunsPageChange(p: number) {
  runsPage.value = p
  loadRuns()
}

function onRunsPageSizeChange(ps: number) {
  runsPageSize.value = ps
  runsPage.value = 1
  loadRuns()
}

async function runEvolution() {
  evolving.value = true
  try {
    const r = await api.post<{ feedback_count: number; rules_added: string[] }>('/api/v1/style/evolution')
    message.success(`进化完成：处理 ${r.feedback_count} 条反馈，新增 ${r.rules_added.length} 条规则`)
    runsPage.value = 1
    rulesPage.value = 1
    await Promise.all([loadRuns(), loadRules()])
  } finally {
    evolving.value = false
  }
}

// ---- 范文提炼 ----
const extractUrls = ref('')
const extracting = ref(false)
const proposal = ref<ExtractProposal | null>(null)
const applying = ref(false)

async function analyze() {
  const urls = extractUrls.value
    .split('\n')
    .map((u) => u.trim())
    .filter(Boolean)
  if (!urls.length) {
    message.warning('请输入至少一个范文链接（每行一个）')
    return
  }
  extracting.value = true
  proposal.value = null
  try {
    proposal.value = await api.post<ExtractProposal>('/api/v1/style/extract', { urls })
    if (proposal.value.fetch_errors.length) {
      message.warning(`有 ${proposal.value.fetch_errors.length} 个链接抓取失败`)
    }
  } finally {
    extracting.value = false
  }
}

async function applyProposal() {
  if (!proposal.value) return
  applying.value = true
  try {
    const r = await api.post<{ added_rules: string[] }>('/api/v1/style/extract/apply', {
      style_rules: proposal.value.style_rules,
      category: proposal.value.category || undefined,
    })
    message.success(`已添加 ${r.added_rules.length} 条规则`)
    proposal.value = null
    extractUrls.value = ''
    rulesPage.value = 1
    await loadRules()
  } finally {
    applying.value = false
  }
}

onMounted(async () => {
  await meta.ensure()
  await Promise.all([loadRules(), loadCorpus(), loadRuns()])
})

const sourceOptions = [
  { label: '全部来源', value: '' },
  { label: 'GitHub', value: 'github' },
  { label: '博客', value: 'blog' },
  { label: 'Twitter', value: 'twitter' },
]
</script>

<template>
  <div style="max-width: 1000px; margin: 0 auto">
    <n-card :bordered="false">
      <n-tabs type="line" default-value="rules" animated>
        <!-- ============ 规则 ============ -->
        <n-tab-pane name="rules" tab="风格规则">
          <n-space align="center" style="margin-bottom: 12px">
            <n-input v-model:value="newRule" placeholder="新增一条写作规则，例如：句尾不加句号" style="width: 380px" @keydown.enter="addRule" />
            <n-select v-model:value="newRuleCategory" :options="meta.categories.map((c) => ({ label: c.label, value: c.key }))" placeholder="限定分类（可选）" clearable style="width: 200px" />
            <n-button type="primary" @click="addRule">添加</n-button>
            <n-select v-model:value="ruleFilter" :options="[{ label: '全部分类', value: '' }, ...meta.categories.map((c) => ({ label: c.label, value: c.key }))]" placeholder="筛选" clearable style="width: 180px; margin-left: auto" @update:value="onRuleFilterChange" />
          </n-space>
          <n-list :show-divider="false" :loading="rulesLoading">
            <n-list-item v-for="rule in rules" :key="rule.id">
              <div style="display: flex; align-items: center; gap: 12px; width: 100%">
                <n-switch size="small" :value="rule.enabled" @update:value="toggleRule(rule)" />
                <span :style="{ flex: 1, opacity: rule.enabled ? 1 : 0.45 }">{{ rule.rule }}</span>
                <n-tag v-if="rule.category" size="small" :bordered="false">{{ meta.categoryLabel(rule.category) }}</n-tag>
                <n-tag size="small" :bordered="false" :type="rule.source === 'evolution' ? 'success' : rule.source === 'article_import' ? 'info' : 'default'">
                  {{ rule.source }}
                </n-tag>
                <n-text depth="3" style="font-size: 11px">权重 {{ rule.weight.toFixed(1) }}</n-text>
                <n-button size="tiny" quaternary type="error" @click="deleteRule(rule)">删除</n-button>
              </div>
            </n-list-item>
          </n-list>
          <div style="display: flex; justify-content: flex-end; margin-top: 12px">
            <n-pagination
              v-model:page="rulesPage"
              v-model:page-size="rulesPageSize"
              :item-count="rulesTotal"
              :page-sizes="[10, 20, 50]"
              show-size-picker
              size="small"
              @update:page="onRulesPageChange"
              @update:page-size="onRulesPageSizeChange"
            />
          </div>
        </n-tab-pane>

        <!-- ============ 语料库 ============ -->
        <n-tab-pane name="corpus" tab="语料库">
          <n-space align="center" style="margin-bottom: 12px">
            <n-input v-model:value="importDir" placeholder="本地目录路径，导入其中所有 .md/.txt/.html 文章" style="width: 420px" />
            <n-button type="primary" :loading="importing" @click="importCorpus">导入目录</n-button>
            <n-button :loading="corpusLoading" @click="reclassify">全部重新分类</n-button>
          </n-space>
          <n-list :show-divider="false">
            <n-list-item v-for="item in corpus" :key="item.id">
              <div style="display: flex; align-items: center; gap: 12px">
                <span style="flex: 1">{{ item.title }}</span>
                <n-tag v-if="item.category" size="small" :bordered="false">{{ meta.categoryLabel(item.category) }}</n-tag>
                <n-text depth="3" style="font-size: 11px">{{ fmtTime(item.created_at) }}</n-text>
              </div>
            </n-list-item>
          </n-list>
          <div style="display: flex; justify-content: flex-end; margin-top: 12px">
            <n-pagination
              v-model:page="corpusPage"
              v-model:page-size="corpusPageSize"
              :item-count="corpusTotal"
              :page-sizes="[10, 20, 50]"
              show-size-picker
              size="small"
              @update:page="onCorpusPageChange"
              @update:page-size="onCorpusPageSizeChange"
            />
          </div>
        </n-tab-pane>

        <!-- ============ 进化 ============ -->
        <n-tab-pane name="evolution" tab="进化">
          <n-space align="center" style="margin-bottom: 12px">
            <n-text depth="3">根据最近的反馈打分，让 AI 沉淀新的风格规则。</n-text>
            <n-button type="primary" :loading="evolving" @click="runEvolution" style="margin-left: auto">运行进化</n-button>
          </n-space>
          <n-empty v-if="!runs.length" description="还没有进化记录：先在任务页打反馈，再回来运行进化" />
          <n-list v-else :show-divider="false">
            <n-list-item v-for="run in runs" :key="run.id">
              <div style="display: flex; flex-direction: column; gap: 4px">
                <div style="display: flex; align-items: center; gap: 8px">
                  <n-tag size="small" type="success" :bordered="false">{{ run.feedback_count }} 条反馈</n-tag>
                  <n-text>{{ run.summary }}</n-text>
                  <n-text depth="3" style="font-size: 11px; margin-left: auto">{{ fmtTime(run.created_at) }}</n-text>
                </div>
                <n-space size="small">
                  <n-tag v-for="(r, i) in run.rules_added" :key="i" size="small" :bordered="false">+ {{ r }}</n-tag>
                </n-space>
              </div>
            </n-list-item>
          </n-list>
          <div style="display: flex; justify-content: flex-end; margin-top: 12px">
            <n-pagination
              v-model:page="runsPage"
              v-model:page-size="runsPageSize"
              :item-count="runsTotal"
              :page-sizes="[10, 20, 50]"
              show-size-picker
              size="small"
              @update:page="onRunsPageChange"
              @update:page-size="onRunsPageSizeChange"
            />
          </div>
        </n-tab-pane>

        <!-- ============ 范文提炼 ============ -->
        <n-tab-pane name="extract" tab="范文提炼">
          <n-text depth="3" style="display: block; margin-bottom: 12px">
            贴几篇你喜欢的公众号文章链接，AI 会提炼出可复用的风格规则。
          </n-text>
          <n-input
            v-model:value="extractUrls"
            type="textarea"
            :rows="4"
            placeholder="每行一个文章链接，最多 20 篇"
            style="margin-bottom: 12px"
          />
          <n-button type="primary" :loading="extracting" @click="analyze">开始分析</n-button>

          <n-card v-if="proposal" title="提炼结果（确认后入库生效）" size="small" style="margin-top: 16px">
            <n-text strong>识别分类：{{ meta.categoryLabel(proposal.category) || '未识别' }}</n-text>
            <ul style="padding-left: 18px; margin: 8px 0">
              <li v-for="(rule, i) in proposal.style_rules" :key="i" style="font-size: 13px; margin-bottom: 2px">{{ rule }}</li>
            </ul>
            <n-alert v-if="proposal.fetch_errors.length" type="warning" style="margin-bottom: 8px">
              {{ proposal.fetch_errors.map((e) => e.url).join('、') }} 抓取失败，已忽略
            </n-alert>
            <n-space>
              <n-button type="primary" :loading="applying" @click="applyProposal">应用这些规则</n-button>
              <n-button @click="proposal = null">放弃</n-button>
            </n-space>
          </n-card>
        </n-tab-pane>
      </n-tabs>
    </n-card>
  </div>
</template>
