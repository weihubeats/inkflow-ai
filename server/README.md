# InkFlow 服务端（server/）

AI 自媒体工场的可部署单体：FastAPI 后端直接托管 Vue 3 构建产物。
项目总览、技术架构与完整用法见仓库根 [`README.md`](../README.md)，
日常操作见 [`docs/usage.md`](../docs/usage.md)，架构见 [`docs/architecture.md`](../docs/architecture.md)。

## 快速开始（在 `server/` 下执行）

```bash
# 1) 后端（Python 3.11+）
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
uvicorn inkflow.main:app --reload        # http://127.0.0.1:8000

# 2) 前端（Node 18+，首次或 web/ 代码改动时）
cd web && npm install && npm run build && cd ..

# 3) 打开 http://127.0.0.1:8000 即可使用
```

不配置任何 API Key 也能跑：默认 `LLM_PROVIDER=mock`，全流程可体验（生成的是模拟文章）。

前端开发模式（改 `web/` 代码时用，支持热更新）：

```bash
cd web && npm run dev                    # http://localhost:5173，/api 代理到 8000
```

## 目录

```
server/
├── inkflow/      # Python 包：api / core / models / services / prompts（模板与数据文件）
├── web/          # Vue 3 + Naive UI + Pinia 单页应用
├── tools/        # 离线小工具：import-corpus（语料导入）、evaluate-style（风格评估）
├── tests/        # pytest，全部 mock，离线可跑
├── migrations/   # Alembic 迁移（启动时自动执行）
└── data/         # 运行时数据（git 忽略）：app.db / vector_store.jsonl / images/
```

## 测试

```bash
pytest            # 全部 mock，离线可跑
```
