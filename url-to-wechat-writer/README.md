# URL to WeChat Writer

把一个链接（GitHub 仓库 / 博客文章 / 推文）变成一篇「小奏技术」风格的微信公众号文章：
自动抓取 → 解析 → LLM 理解与创作 → 标题候选 → 在线编辑 → 导出 Markdown + 配图到 `../wechat-tech-articles/`。

> **日常使用说明见 [docs/usage.md](docs/usage.md)**（各页面操作、风格闭环玩法、配置细节、常见问题）。

## 快速开始

```bash
# 1) 后端（Python 3.11+）
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload        # http://127.0.0.1:8000

# 2) 前端（Node 18+，首次或前端代码改动时）
cd frontend && npm install && npm run build && cd ..

# 3) 打开 http://127.0.0.1:8000 即可使用（后端直接托管前端构建产物）
```

不配置任何 API Key 也能跑：默认 `LLM_PROVIDER=mock`，全流程可体验（生成的是模拟文章）。

前端开发模式（改前端代码时用，支持热更新）：

```bash
cd frontend && npm run dev           # http://localhost:5173，/api 代理到 8000
```

## 功能

- **任务台**：提交链接自动生成文章；实时进度（抓取→解析→配图→理解→大纲→正文→标题→组装→导出）；排队/优先级/取消/重试（抓取失败可粘贴正文重试）。
- **热点搜集**：多来源热点榜（GitHub Trending 按语言/周期、Hacker News 等，来源目录 `app/trending_sources.json` 可自由增删），AI 生成中文说明，看中的条目一键转成生成任务。
- **生成模式**：`创作`（理解素材后按公众号风格重写）/ `忠实译`（逐段忠实转成中文，不改编不删减）。
- **抓取降级链**：直连抓取 → Medium JSON → Reader API（r.jina.ai）→ Wayback 存档 → 手动粘贴正文。
- **任务详情**：标题候选打分选择、Markdown 分屏实时预览、一键复制到公众号（富文本粘贴保留样式）、段落改写、素材配图、导出。
- **去 AI 味**：创作模式正文写完自动对照「AI 味审查清单」（套话/空洞拔高/排比/节奏均匀等，可在设置页编辑 `app/prompts/deai_rules.j2`）审查改写一遍；任务详情页也可手动重跑。可在设置页关闭。
- **自动导出**：生成/保存终稿后自动把 Markdown 写入 `ARTICLE_OUTPUT_DIR`（默认 `../wechat-tech-articles/`），配图复制到其 `images/` 子目录并改写为相对路径。
- **风格工场**：
  - *风格规则*：可开关的写作规则，注入每次生成（自动过滤逼模型编造数据的规则）；
  - *语料库*：导入本地历史文章，向量化检索相似片段作为风格参考；
  - *进化*：根据反馈打分自动沉淀新规则；
  - *范文提炼*：贴几篇范文 URL，AI 提炼风格规则。
- **设置**：AI 服务（任意 OpenAI 兼容接口，内置 SenseNova/DeepSeek/智谱/Moonshot/通义/OpenAI/SiliconFlow/Ollama 预设与连通性测试）、抓取、生成与品牌（署名/页脚/导出目录）。所有配置保存到数据库立即生效，无需重启；未配置的键回退 `.env` 默认值。Prompt 模板（`app/prompts/*.j2`）支持在线编辑，保存即生效。

## 配置

两档配置，同一份键名（见 `.env.example` 与设置页）：

| 层 | 说明 |
|---|---|
| `.env` / 环境变量 | 启动默认值；`DATABASE_URL`、`IMAGE_DIR` 等进程级配置只能在这里改 |
| Web 设置页 → 数据库 | 运行时覆盖，保存即生效；清空某项并保存即回退 `.env` |

数据库覆盖优先于 `.env`（例如设置页里配过的 API Key 优先于 `.env` 里的）。

## 架构

见 [docs/architecture.md](docs/architecture.md)。要点：

```
app/
├── core/          # 配置注册表 / 常量唯一来源 / 错误 / 工具
├── models/        # SQLModel 实体（SQLite，Alembic 迁移）
├── api/           # /api/v1 纯 JSON REST（meta / jobs / style / settings）
├── services/
│   ├── pipeline/  # 编排 + 抓取/解析/生成/组装/导出各阶段
│   ├── llm/       # Provider（mock / OpenAI 兼容），服务商重试怪癖由模型目录 profile 驱动
│   ├── style/     # 风格规则 / 语料库 / 反馈 / 进化 / 范文提炼
│   └── queue.py   # 优先级队列 + 守护线程池
├── prompts/       # Jinja2 模板（可按来源类型覆盖：outline.github.j2）
frontend/          # Vue 3 + Naive UI + Pinia 单页应用
tests/             # pytest（mock provider，无需网络）
```

## 测试

```bash
pytest            # 全部 mock，离线可跑
```
