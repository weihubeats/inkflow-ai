# URL to WeChat Writer

输入 URL，自动生成微信公众号文章。支持博客、GitHub、Twitter/X 来源，支持多轮迭代优化和个人风格库。

## 功能

- **URL 抓取**：博客、GitHub（仓库/README/Issue/Release）、Twitter/X（降级为手动粘贴）
- **多层抓取降级**：直连 → Medium JSON 接口 → Reader API（r.jina.ai）→ Wayback Machine → 手动粘贴，自动绕过 403/登录墙/反爬
- **忠于素材生成**：写段时把原文全文注入 prompt，理解阶段抽取原文真实数据白名单，并过滤风格库中逼模型编造数据的规则
- **图片自动下载**：素材里的配图自动下载到 `data/images/<job>/`，生成时以 `![配图]` 贴进正文，网页通过 `/images` 路由预览，HTML 渲染为 `<img>`
- **自动导出到目录**：生成完成/保存最终稿后，自动把 Markdown 写入 `ARTICLE_OUTPUT_DIR`（默认 `../wechat-tech-articles`），配图复制到该目录的 `images/` 子目录并改写为相对路径引用；任务详情页可手动「导出到目录」，删除任务时自动清理导出文件
- **AI 生成**：理解素材 → 设计大纲 → 分段生成 → 10 个候选标题 → 组装文章
- **多轮迭代**：可逐段重写，支持修改意见持续优化
- **风格库**：导入历史文章目录，建立个人风格库，生成时自动注入风格上下文
- **反馈进化**：提交评分和意见，定期自动总结风格规则，提升生成质量
- **公众号 HTML**：输出带 inline style 的 HTML，可直接粘贴到公众号编辑器
- **Mock 模式**：无需 API Key 即可本地运行测试

## 快速开始

```bash
# 1. 安装
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# 2. 配置（可选，默认 mock 模式无需配置）
cp .env.example .env
# 编辑 .env 填入 API Key

# 3. 启动
uvicorn app.main:app --reload

# 4. 打开 http://127.0.0.1:8000
```

## Mock 模式（无 API Key）

默认 `LLM_PROVIDER=mock`，使用模拟 LLM 返回结构化响应。无需任何 API Key 即可完整体验所有功能。

## 配置真实 LLM

```env
LLM_PROVIDER=openai
LLM_API_KEY=sk-xxx
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
```

支持任意 OpenAI 兼容 API（DeepSeek / Claude / 火山引擎等）。

## 使用流程

1. **首页** → 输入 URL → 提交生成
2. **任务列表** → 查看所有任务状态
3. **任务详情** → 选择标题 → 编辑正文 → 逐段重写 → 提交反馈
4. **文章库** → 导入本地文章目录 → 建立风格库
5. **设置** → 管理风格规则 → 手动触发进化

## 测试

```bash
pytest
# 41 passed
```

## 技术栈

- Python 3.11+ / FastAPI / SQLModel / SQLite
- Jinja2 + HTMX + Tailwind CDN（无前端构建）
- trafilatura + BeautifulSoup 内容提取
- 本地 JSONL + numpy 向量存储
- FastAPI BackgroundTasks 异步任务

## 项目结构

```
app/
  main.py              # FastAPI 应用入口
  config.py            # pydantic-settings 配置
  database.py          # SQLModel 数据库
  models.py            # 数据模型
  schemas.py           # Pydantic 请求/响应
  utils.py             # Markdown → 公众号 HTML 等工具
  services/
    url_service.py     # URL 识别与安全
    fetcher.py         # 博客/GitHub/Twitter 抓取
    parser.py          # 内容解析
    llm.py             # LLM Provider 抽象层
    embedding.py       # Embedding Provider
    vector_store.py    # 本地向量存储
    style_service.py   # 风格库服务
    generator.py       # 文章生成器
    job_service.py     # 任务服务
    feedback_service.py # 反馈服务
    evolution_service.py # 自动进化
  api/                 # FastAPI 路由
  templates/           # Jinja2 模板
  prompts/             # Jinja2 prompt 模板
```

## 限制

- Twitter/X 自动抓取未实现，需手动粘贴正文
- 仅支持 OpenAI 兼容 API 格式
- 向量检索使用简单余弦相似度，无向量数据库
- 默认 SQLite 单文件存储，不支持高并发写入
- 被登录墙/反爬拦截且降级链全部失败的文章，需手动粘贴正文（r.jina.ai 免费但限流，可配 `READER_API_KEY` 或用自建 Reader 服务）
