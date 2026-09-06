# 技术架构（InkFlow · AI 自媒体工场）

单体 FastAPI 应用 + Vue 3 SPA，SQLite 存储，为单人自用设计——队列用线程池、向量检索用 JSONL + numpy，
不引入 Celery / 向量数据库这类重依赖。

## 仓库布局

```
inkflow-ai/
├── server/           # 服务端单体（后端 + 前端托管，唯一可部署单元）
│   ├── inkflow/      # Python 包：api / core / models / services / prompts
│   ├── web/          # Vue 3 SPA（构建产物由 FastAPI 直接托管）
│   ├── tools/        # 离线小工具：语料导入、风格评估
│   ├── tests/        # pytest（mock provider，离线可跑）
│   ├── migrations/   # Alembic 迁移
│   └── data/         # 运行时数据（git 忽略）：SQLite / 向量库 / 已下载配图
├── data/articles/    # 生成文章输出（Markdown + images/，随仓库版本管理）
├── docs/             # 架构与使用文档
└── .opencode/skills/inkflow-writer/  # 写作方法论（给 AI 用的 Skill）
```

## 总览

```mermaid
flowchart LR
    subgraph 前端
        SPA[Vue 3 + Naive UI SPA]
    end
    subgraph 后端 FastAPI
        API["/api/v1 纯 JSON"]
        Q[queue.py 优先级队列+线程池]
        R[pipeline/runner 编排]
        S[services/style/ 风格闭环]
        C[services/runtime_config 配置合并]
    end
    subgraph 阶段 pipeline/
        F[fetch 抓取降级链] --> P[parse 解析]
        P --> IMG[images 配图下载]
        IMG --> U[generate 理解/大纲/正文/标题]
        U --> A[assemble 组装/排版]
        A --> E[export 导出到 data/articles]
    end
    DB[(SQLite app.db)]
    V[(vector_store.jsonl)]
    SPA -->|轮询 /api/v1/*| API
    API --> Q --> R
    R --> F & P & IMG & U & A & E
    R --> S
    S --> V
    API & R & S --> C
    C --> DB
    API --> DB
```

## 目录职责（以下路径相对于 `server/`）

| 路径 | 职责 |
|---|---|
| `inkflow/core/config.py` | **唯一配置注册表**。`Settings`（.env 进程级）+ `SETTING_SPECS`（运行时可编辑键的元信息：分组/类型/默认值）。合并逻辑在 `services/runtime_config.py`：数据库 `app_settings` 覆盖 > `.env` 默认值，保存即生效 |
| `inkflow/core/constants.py` | **常量唯一来源**：文章分类、任务步骤（进度条）、生成模式、各阶段字符/token 上限。前端通过 `GET /api/v1/meta` 获取，杜绝多处手工同步 |
| `inkflow/core/errors.py` | `AppError/NotFoundError` 领域异常，统一映射 `{detail}` 错误信封（404/400/500） |
| `inkflow/db.py` | 引擎与会话；SQLite 统一开 `busy_timeout` + `WAL`；启动时新库 `create_all + stamp`，旧库 `alembic upgrade head` |
| `migrations/` | Alembic schema 迁移（``migrations.ini``）。`0001_v2_baseline` 兼容 v1 存量库（删除 prompt_templates/trending_repos） |
| `inkflow/models/` | SQLModel 实体 + 枚举 + `Relationship` |
| `inkflow/api/` | 纯 JSON 路由：`meta`（常量下发）/ `jobs`（任务全生命周期）/ `style`（规则/语料/进化/提炼）/ `settings`（配置/模型目录/连通性测试/Prompt 编辑）。请求体 DTO 在 `schemas.py` |
| `inkflow/services/pipeline/` | 生成管线。`runner.py` 只做编排（认领→阶段推进→进度落库→取消检查点）；`fetch/parse/images/generate/assemble/export` 各管一段 |
| `inkflow/services/llm/` | Provider 抽象。`OpenAICompatibleLLMProvider` 的重试怪癖（如 SenseNova 推理模型丢 content）不在代码里写分支，由 `model_catalog.json` 对应 base_url 的 `profile` 字段数据驱动 |
| `inkflow/services/style/` | 风格闭环：`rules`（规则+编造类过滤+上下文拼装）、`corpus`（语料导入/向量化/检索）、`feedback`、`evolution`、`extract`（范文提炼） |
| `inkflow/services/prompts.py` | **模板唯一解析器**。`prompts/{name}.j2` 全局，`prompts/{name}.{source_type}.j2` 按来源覆盖；设置页可在线编辑文件，auto_reload 即时生效 |
| `inkflow/services/queue.py` | PriorityQueue + 守护线程池；原子认领任务；重启恢复卡住的任务 |
| `server/web/` | Vue 3 + Vite + Naive UI + Pinia。八个页面：任务台 / 任务详情 / 文章列表 / AI 媒体 / 图片库 / 热点搜集 / 风格工场 / 设置。`npm run build` 产物由 FastAPI 托管，SPA fallback 到 index.html |

## 任务生命周期

1. `POST /api/v1/jobs`：URL 规范化 + SSRF 校验 → 来源去重 → 建任务（queued）→ 入队
2. worker 原子认领（`UPDATE ... WHERE status='queued'`）→ processing
3. 抓取（博客四级降级链 / GitHub API / Twitter 手动粘贴）→ 解析 → 配图下载（GitHub 装饰图过滤）
4. 理解（摘要/要点/**关键数据白名单**/角度/分类）→ 拼装风格上下文（生效规则 + 语料相似片段）
5. 创作：大纲 → 整篇成文（避免分段重复）；忠实译：按段落分组逐段转写
6. 10 个标题候选 → 组装（清理编造版权行/系列框架句、插配图、GitHub 补来源链接、追加品牌页脚）→ done
7. 自动导出 Markdown + 配图到 `ARTICLE_OUTPUT_DIR`；后续选标题/改写/保存终稿都会重新导出

## 数据模型

`Source` 1—N `GenerationJob` 1—N `TitleCandidate` / `GenerationVersion` / `Feedback`；`Source` 1—N `ParsedContent`。
独立表：`UserArticle`（语料）、`StyleRule`、`EvolutionRun`、`AppSetting`（运行时配置覆盖）。
任务本体用 JSON 列存文档型数据（understand/outline/sections/progress/prompts_used），保留完整「当时用的 prompt」便于排查。

## 设计取舍

- **单人自用**：不做认证；轮询任务进度（2s）而非 WebSocket，够用且简单。
- **Prompt 文件化管理**：v1 的 DB 模板级联（source_type×category×版本）会在启动时播种、之后冻结，导致「改文件不生效」的坑；v2 只认文件，消除了双源。
- **服务商怪癖数据化**：`model_catalog.json` 的 `base_urls[].profile` 声明重试行为，换服务商不改代码。
- **规则注入而非改 prompt**：范文提炼/进化产出的规则经 `build_style_context` 注入生成 prompt，不再需要单独改模板。
