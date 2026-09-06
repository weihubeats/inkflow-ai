/** 后端 /api/v1 的类型定义与请求封装。 */

// ---- 元信息 ----

export interface CategoryInfo {
  key: string
  label: string
  description: string
}

export interface KeyValuePair {
  key: string
  label: string
}

export interface JobStep {
  key: string
  label: string
  pct: number
}

export interface Meta {
  categories: CategoryInfo[]
  source_types: KeyValuePair[]
  generation_modes: KeyValuePair[]
  job_steps: JobStep[]
}

// ---- 任务 ----

export interface JobProgress {
  step?: string
  label?: string
  pct?: number
  detail?: string
}

export interface JobListItem {
  id: number
  url: string
  source_type: string
  status: string
  generation_mode: string
  error_message: string | null
  rating: number | null
  priority: number
  created_at: string
  progress: JobProgress
  article_file: string | null
}

export interface TitleItem {
  id: number
  text: string
  style: string | null
  score: number
  selected: boolean
}

export interface JobDetail {
  id: number
  status: string
  generation_mode: string
  priority: number
  user_requirements: string | null
  progress: JobProgress
  error_message: string | null
  url: string
  source_type: string
  source_title: string
  summary: string | null
  understand: {
    summary?: string
    key_points?: string[]
    key_data?: unknown[]
    angle?: string
    category?: string
  }
  titles: TitleItem[]
  selected_title_id: number | null
  sections: { id: string; title: string; content: string }[]
  article_markdown: string | null
  article_html: string | null
  images: { url: string; file_path: string; web_path: string }[]
  cover_image: string | null
  final_content: string | null
  rating: number | null
  feedback_comment: string | null
  prompts_used: Record<string, unknown>
  exported_file_path: string | null
  created_at: string
  updated_at: string
}

// ---- 图片库 ----

export interface ImageAsset {
  id: number
  filename: string
  web_path: string
  file_path: string
  size_bytes: number
  mime_type: string | null
  tags: string[]
  used_by: { job_id: number; title: string }[]
  created_at: string | null
}

export interface ImageTagCount {
  tag: string
  count: number
}

// ---- AI 媒体库（提示词 + 效果图/视频） ----

export interface AiMediaItem {
  id: number
  kind: 'image' | 'video'
  filename: string
  web_path: string
  file_path: string
  size_bytes: number
  mime_type: string | null
  prompt: string
  model: string | null
  source_id: number | null
  source: { id: number; filename: string; web_path: string; kind: string } | null
  derived_count: number
  created_at: string | null
}

// ---- 文章列表（导出目录） ----

export interface ArticleItem {
  filename: string
  title: string
  size_bytes: number
  word_count: number
  cover: string | null
  job_id: number | null
  updated_at: string
}

export interface ArticleDetail extends ArticleItem {
  content: string
}

// ---- 配置 ----

export interface SettingSpec {
  key: string
  label: string
  group: string
  type: string
  options: string[]
  placeholder: string
  help: string
  default: string
}

export interface SecretValue {
  masked: string
  configured: boolean
}

export interface SettingsView {
  config: Record<string, string | SecretValue>
  specs: SettingSpec[]
  groups: Record<string, string>
}

export interface CatalogProvider {
  key: string
  name: string
  base_urls: { url: string; note?: string }[]
  chat_models: { id: string; label: string }[]
  embedding_models: { id: string; label: string }[]
  docs_url?: string
  notes?: string
}

// ---- 风格 ----

export interface StyleRuleItem {
  id: number
  rule: string
  weight: number
  source: string
  enabled: boolean
  category: string | null
  created_at: string
}

export interface CorpusItem {
  id: number
  title: string
  category: string | null
  file_path: string | null
  created_at: string
}

export interface EvolutionRunItem {
  id: number
  summary: string | null
  rules_added: string[]
  feedback_count: number
  created_at: string
}

export interface ExtractProposal {
  articles: Record<string, string>[]
  category: string
  style_rules: string[]
  fetch_errors: { url: string; error: string }[]
}

export interface PromptFile {
  scope: string
  scope_label: string
  file_name: string
}

export interface PromptItem {
  name: string
  purpose: string
  files: PromptFile[]
}

export interface TrendingSourceDef {
  key: string
  name: string
  type: string
  category: string
  params: Record<string, unknown>
  enabled: boolean
}

export interface TrendingItemData {
  id: number
  date: string
  source_key: string
  rank: number
  title: string
  url: string
  description: string | null
  ai_summary: string | null
  extra: Record<string, unknown>
  created_at: string
}

export interface StatsOverview {
  jobs: {
    total: number
    by_status: Record<string, number>
    recent: { id: number; url: string; source_type: string; status: string; created_at: string }[]
  }
  articles: { exported: number }
  images: { total: number }
  ai_media: { total: number }
  trending: { today: number }
  style: { rules_total: number; rules_enabled: number; corpus: number; feedback: number }
}

export type Json = Record<string, unknown>

export function isSecretValue(v: string | SecretValue | undefined): v is SecretValue {
  return typeof v === 'object' && v !== null && 'masked' in v
}
