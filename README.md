# InkFlow · AI 自媒体工场

把一个链接（GitHub 仓库 / 博客文章 / 推文）变成一篇个人公众号风格的微信公众号文章：
自动抓取 → 解析 → LLM 理解与创作 → 标题候选 → 在线编辑 → 导出 Markdown + 配图到 `data/articles/`。

> 日常使用看 [`docs/usage.md`](docs/usage.md)（页面操作、风格闭环玩法、配置细节、常见问题）；
> 架构设计看 [`docs/architecture.md`](docs/architecture.md)。

## 功能一览

- **任务台**：提交链接自动生成文章；实时进度（抓取→解析→配图→理解→大纲→正文→去 AI 味→标题→组装→导出）；排队 / 优先级 / 取消 / 重试（抓取失败可粘贴正文重试）。
- **热点搜集**：多来源热点榜（GitHub Trending、Hacker News、V2EX、微信热文、Reddit、X 趋势等），AI 生成中文说明，看中的条目一键转成生成任务。
- **生成模式**：`创作`（理解素材后按公众号风格重写）/ `忠实译`（逐段忠实转成中文，不改编不删减）。
- **抓取降级链**：直连抓取 → Medium JSON → Reader API → Wayback 存档 → 手动粘贴正文。
- **任务详情**：标题候选打分选择、Markdown 分屏实时预览、一键复制到公众号（富文本粘贴保留样式）、段落改写、素材配图、导出。
- **去 AI 味**：创作模式自动对照「AI 味审查清单」审查改写一遍（清单在 `server/inkflow/prompts/deai_rules.j2`，可在线编辑）。
- **自动导出**：生成 / 保存终稿后自动写入 `data/articles/`，配图复制到其 `images/` 子目录并改写为相对路径。
- **风格工场**：风格规则 → 语料库（向量检索相似片段）→ 反馈打分 → 进化沉淀新规则；范文提炼可从别人的好文章一次性导入规则。
- **设置**：AI 服务（任意 OpenAI 兼容接口 + 多家预设与连通性测试）、抓取、生成与品牌。保存到数据库即生效；Prompt 模板（`server/inkflow/prompts/*.j2`）支持在线编辑。

## 技术架构

单体 FastAPI 应用 + Vue 3 SPA，SQLite 存储，为单人自用设计，详情见 [`docs/architecture.md`](docs/architecture.md)。要点：

```
                    ┌─ 任务台 / 热点 / 风格工场 / 设置（轮询 /api/v1/*）
server/web (Vue 3) ─┤
                    └─ FastAPI 托管 web/dist（唯一入口 :8000）

server/inkflow (Python 包)
├── api/        # /api/v1 纯 JSON REST：meta / jobs / articles / images / ai-media / style / settings / trending
├── core/       # 配置注册表 / 常量唯一来源 / 错误 / 工具
├── models/     # SQLModel 实体（SQLite，Alembic 迁移）
├── services/
│   ├── pipeline/  # 生成管线：fetch → parse → images → generate → assemble → export
│   ├── llm/       # Provider 抽象（mock / OpenAI 兼容），服务商怪癖由模型目录数据驱动
│   ├── style/     # 风格闭环：规则 / 语料库 / 反馈 / 进化 / 范文提炼
│   └── queue.py   # 优先级队列 + 守护线程池
└── prompts/    # Jinja2 模板（支持按来源类型覆盖，在线编辑即时生效）

数据：server/data/（app.db / vector_store.jsonl / images/，git 忽略）
输出：data/articles/（Markdown + images/，随仓库版本管理）
```

关键设计取舍：不做认证（单人自用）；轮询进度而非 WebSocket；Prompt 纯文件管理（改文件即生效）；
服务商重试怪癖数据化（`model_catalog.json` 的 `profile` 字段）；风格规则注入 prompt 而非改模板；
「关键数据白名单」+ 编造型规则过滤双保险防 LLM 编造数据。

## 目录结构

```
inkflow-ai/
├── README.md                  # 本文件
├── docs/                      # architecture.md（架构）/ usage.md（使用）
├── server/                    # 服务端单体（唯一可部署单元），说明见 server/README.md
│   ├── inkflow/               # Python 包（原 app/）
│   ├── web/                   # Vue 3 前端（原 frontend/）
│   ├── tools/                 # 离线工具（原 scripts/）：import-corpus / evaluate-style
│   ├── tests/                 # pytest
│   ├── migrations/            # Alembic 迁移
│   └── data/                  # 运行时数据（git 忽略）
├── data/articles/             # 生成文章输出（原 wechat-tech-articles/）
└── .opencode/skills/inkflow-writer/  # 写作方法论 Skill（原 wechat-writer）
```

## 快速开始

```bash
# 1) 后端（Python 3.11+，在 server/ 下执行）
cd server
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
uvicorn inkflow.main:app --reload        # http://127.0.0.1:8000

# 2) 前端（Node 18+，首次或改了 web/ 代码时）
cd web && npm install && npm run build && cd ..

# 3) 打开 http://127.0.0.1:8000 即可使用
```

不配置任何 API Key 也能跑：默认 `LLM_PROVIDER=mock`，全流程可体验（生成的是模拟文章）。
生产配置（API Key、模型、抓取 Token、导出目录）在 Web 设置页完成，保存即生效；
进程级配置（数据库路径、线程数）走 `server/.env`（模板见 `server/.env.example`）。

```bash
pytest            # 在 server/ 下执行，全部 mock，离线可跑
```

## 备份 / 换电脑

就三样：`server/data/`（数据库 + 向量库 + 已下载配图）、`server/inkflow/prompts/`（你的模板）、
`data/articles/`（生成的文章）。`server/.env` 别忘了带。数据库结构升级由启动时 Alembic 自动完成。

## 历史命名对照

2026-09 重命名为 InkFlow，旧路径对照（Git 会保留重命名历史，`git log --follow` 可追溯）：

| 旧 | 新 |
|---|---|
| `url-to-wechat-writer/` | `server/` |
| `…/app/`（Python 包） | `server/inkflow/` |
| `…/frontend/` | `server/web/` |
| `…/scripts/` | `server/tools/`（`import_articles`→`import-corpus`，`evaluate`→`evaluate-style`） |
| `wechat-tech-articles/` | `data/articles/` |
| `…/docs/` | 仓库根 `docs/` |
| skill `wechat-writer` | `inkflow-writer` |
| `uvicorn app.main:app` | `uvicorn inkflow.main:app`（在 `server/` 下） |
| `ARTICLE_OUTPUT_DIR=../wechat-tech-articles` | `../data/articles` |

> GitHub 仓库名建议同步改为 `inkflow-ai`（Settings → General → Repository name → Rename），
> 本地 `git remote` 地址不变，改名后旧地址会自动跳转。
