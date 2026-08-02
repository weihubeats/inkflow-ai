# URL to WeChat Writer — 架构与运行原理

## 1. 整体架构

```mermaid
flowchart TB
    subgraph Browser["浏览器"]
        UI["页面（Jinja2 + Tailwind + htmx）<br/>index / jobs / job_detail / articles / settings / prompts"]
        JS["app.js<br/>fetch 轮询任务状态(3-5s)"]
    end

    subgraph API["FastAPI 应用 (main.py)"]
        PAGES["routes_pages<br/>页面渲染"]
        JOBS["routes_jobs<br/>任务 CRUD / 重试 / 取消 / 优先级"]
        ART["routes_articles<br/>文章库导入"]
        SET["routes_settings<br/>风格规则"]
        EVO["routes_evolution<br/>风格进化"]
        PRO["routes_prompts<br/>提示词管理"]
    end

    subgraph SVC["服务层"]
        Q["queue.py<br/>后台队列(优先级) + 崩溃恢复"]
        F["fetcher.py<br/>Blog/GitHub/Twitter 抓取"]
        P["parser.py<br/>HTML→Markdown/纯文本"]
        G["generator.py<br/>LLM 生成流水线"]
        ST["style_service.py<br/>风格规则 + 向量检索"]
        LL["llm.py<br/>SenseNova/OpenAI/Mock<br/>重试 + 推理降级"]
        EVS["evolution_service.py<br/>反馈→风格规则"]
        FB["feedback_service.py<br/>反馈记录"]
    end

    DB[("SQLite<br/>sources / generation_jobs /<br/>prompt_templates / style_rules /<br/>feedbacks / user_articles")]
    W[(wechat 文章 Markdown/HTML)]

    Browser --> API
    API --> SVC
    API --> DB
    Q --> G
    G --> F --> P
    G --> LL
    G --> ST
    LL -->|OpenAI 兼容接口| LLMAPI["LLM API<br/>sensenova / openai"]
    ST --> V[(向量库 JSONL)]
    EVO --> LL
    G --> W
```

## 2. 任务生命周期（核心链路）

```mermaid
sequenceDiagram
    participant U as 用户
    participant R as routes_jobs
    participant Q as queue(worker线程)
    participant G as generator
    participant DB as SQLite
    participant LLM as LLM API

    U->>R: POST /jobs (URL)
    R->>DB: 创建 Source + GenerationJob(queued, priority)
    R->>Q: enqueue(job_id)
    Q->>Q: 按 (-priority, id) 出队
    Q->>DB: 原子抢占 UPDATE ... WHERE status='queued' (rowcount=1 才继续)
    Q->>G: process_job(job_id)
    G->>DB: status=processing, updated_at=租约心跳
    G->>LLM: fetch 素材(Blog/GitHub/Twitter)
    G->>G: parse_source 提取正文
    G->>LLM: understand(摘要/关键点/角度) expect_json
    G->>LLM: outline(文章大纲) expect_json
    G->>LLM: section×N 并行生成(max_workers=4)
    G->>LLM: titles(10个候选标题) expect_json
    G->>DB: 保存 TitleCandidate / 文章Markdown+HTML / status=done
    R-->>U: 详情页轮询状态 → 标题选择/重写/保存/反馈
```

## 3. 重试、取消与优先级

```mermaid
flowchart LR
    A[任务状态机] --> B{queued}
    B -->|worker 抢占| C{processing}
    C -->|成功| D[done]
    C -->|LLM 失败| E[failed]
    C -->|用户取消| F[cancelled]
    B -->|用户取消| F
    E -->|重试 POST /retry| B
    F -->|重试| B

    B -->|set_job_priority 提高| B
```

要点：

- **自动调度**：`create_job` 后立即 `enqueue`，worker 线程池（`QUEUE_WORKERS`，默认 2）消费。
- **原子抢占**：`UPDATE ... WHERE status='queued'` 返回 rowcount 判断是否被其他 worker 抢走，避免同任务重复处理（重设优先级重排队的旧队列条目会自然跳过）。
- **取消**：queued 任务直接被 worker 跳过；processing 任务在 fetch/understand/每段生成前检查 `cancelled` 状态，中止处理。
- **崩溃恢复**：启动时 `recover_stale_jobs()` 把超过租约（`JOB_STALE_TIMEOUT`，默认 30 分钟）的 processing 任务重置为 queued 重新入队，历史遗留 queued 任务也会被拾起。
- **LLM 可靠性**（llm.py）：4xx 不重试；5xx/超时/无 content/`finish_reason=length` 自动重试（默认 3 次退避递增）；重试时关闭推理（`thinking: disabled`）+ `max_tokens` 翻倍，应对商汤推理模型丢 content/截断问题。

## 4. 提示词与风格体系

```mermaid
flowchart TB
    subgraph Prompt["提示词管理"]
        PF["app/prompts/*.j2<br/>understand/outline/section/titles/rewrite/style_rules"]
        PT[("prompt_templates 表<br/>name/version/content/active")]
    end

    subgraph Style["风格体系"]
        RULES[("style_rules 表<br/>rule/weight/enabled")]
        VEC[("向量库 JSONL<br/>历史文章片段")]
        EV["evolution_service<br/>反馈评分→LLM 提取新规则"]
    end

    G2["generator 流水线"] --> L1["_load_template()<br/>优先读 DB active 模板<br/>回退 .j2 文件"]
    L1 --> PT
    L1 --> PF
    G2 --> L2["build_style_context()<br/>启用规则 + 相似历史片段"]
    L2 --> RULES
    L2 --> VEC
    U2["用户反馈 feedback"] --> EV --> RULES
```

## 5. 目录结构

```
url-to-wechat-writer/
├── app/
│   ├── main.py                  # FastAPI 入口：init_db → seed → recover_stale_jobs
│   ├── config.py                # pydantic-settings（LLM/队列/超时等可配）
│   ├── database.py              # SQLite 引擎 + 轻量迁移(priority 列)
│   ├── models.py                # SQLModel 表定义
│   ├── utils.py                 # 时间工具(UTC存/本地显示) + markdown→公众号HTML
│   ├── prompts/                 # 默认提示词模板 (*.j2)
│   ├── api/                     # 路由：pages/jobs/articles/settings/evolution/prompts
│   ├── services/
│   │   ├── queue.py             # 优先级队列、取消、优先级、崩溃恢复
│   │   ├── job_service.py       # create_job / retry_job / process_job
│   │   ├── generator.py         # LLM 生成流水线 + 段落清洗 + 并行
│   │   ├── fetcher.py           # Blog/GitHub/Twitter 抓取
│   │   ├── parser.py            # HTML 解析
│   │   ├── llm.py               # LLM provider + 重试/降级
│   │   ├── style_service.py     # 风格规则 + 向量检索
│   │   ├── embedding.py / vector_store.py
│   │   ├── feedback_service.py  # 反馈
│   │   └── evolution_service.py # 反馈→规则进化
│   ├── templates/               # Jinja2 页面
│   └── static/
├── scripts/seed.py              # 种子数据（风格规则 + 提示词）
├── tests/                       # pytest（51 个用例）
└── data/app.db                  # SQLite 数据库
```

## 6. 关键设计决策

| 决策 | 原因 |
|---|---|
| 线程队列而非 Celery | 单机轻量场景，免外部依赖；SQLite + 原子抢占保证一致性 |
| 时间存 UTC、展示本地 | 前端 `new Date(iso)` 渲染，避免时区错乱 |
| 提示词 DB 优先、文件兜底 | 管理页面可实时调整生成策略，误删也能恢复 |
| 段落并行生成 | LLM 调用为 I/O 密集，4 线程并行缩短 3-5 倍耗时 |
| 原子抢占 + 优先级重排队 | 解决重复处理与优先插队，旧条目自动跳过 |
