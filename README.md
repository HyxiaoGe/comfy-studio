# Comfy Studio V3

模块化 AI 视觉创作工作台：**统一平台基建底座 + 可插拔业务工坊**。

- **平台底座（`platform/`）**：统一承载媒体对象存储（MinIO / 本地存储）、毫秒级前置人脸框检测（YuNet ONNX CPU）、支持 **1~5 张多角度特征融合** 的跨业务公共人物库（`identities`）、持久化异步任务队列与实时进度推送（SQLite/PostgreSQL + Redis ARQ + SSE）、跨节点 **一键无痕隐私清理**（`/api/v1/platform/privacy/purge`），以及支持 **🛡️ 局域网隐私模式（数据不出网） / 🌐 联网增强模式** 动态切换的算力网关。
- **业务工坊（`modules/`）**：
  - **图片 AI 换脸（`face_swap`，已上线 MVP）**：支持 1~5 张多角度源脸特征融合与单人/多人合照点选绑定，调度内网常驻 RTX 3060 ComfyUI **V2.3 金字塔无痕换脸引擎（`StudioFaceFusionProSwap`）** —— 内置 Auto 姿态路由（正脸 `InSwapper` + 大侧脸 `HyperSwap-1A 256`）、内缩安全 T 区掩膜、4 层 Burt-Adelson 拉普拉斯金字塔防画皮融合、2D 高低频 LAB 匀光、镜头清晰度自适应对齐与 XSeg/BiSeNet 碎发镜框护盾，实现秒级无痕换脸与滑动对比导出。
  - **视频 AI 换脸（`video_swap`，Phase 2 预留）**：复用同一套人物库与异步队列扩展视频轨迹换脸。
  - **AI 短剧分镜工坊（`short_drama`，待迁回）**：原 V2 短剧引擎与前端已完整归档在 `legacy/`（Git 标签 `v2-legacy-short-drama`），共享 `workflows/` 与 `prompts/` 资产，后续平滑迁入新底座。

---

## 目录结构

```text
comfy-studio/
├── docker-compose.yml               # Dev 服务器生产编排（复用现有 Postgres & Redis，新增 MinIO + API + Worker + Web）
├── docker-compose.dev.yml           # 本机独立开发辅助编排（一键起本地 PG + Redis + MinIO）
├── backend/                         # Python 3.12+ 模块化后端 (FastAPI + SQLAlchemy 2.0 + Alembic + ARQ)
│   ├── alembic/                     # 数据库版本化迁移脚本
│   ├── app/
│   │   ├── core/                    # 配置、异步 DB、S3/本地存储适配、SSE 事件总线、RFC1918 私网围栏、合规预留钩子
│   │   ├── platform/                # 公共能力：settings / providers / media / identities / tasks / face_detector
│   │   └── modules/                 # 业务模块：face_swap (MVP) / video_swap / short_drama
│   └── tests/                       # 平台围栏、工作流拼装与端到端任务流自动化测试
├── frontend/                        # React 19 + TypeScript + Vite + Tailwind v4 + TanStack Query + Zustand
│   └── src/
│       ├── platform/                # AppShell 多工坊导航、网络模式切换、3060 探针、公共人物库、全局任务抽屉
│       └── modules/                 # 业务视图：face-swap（交互式人脸框画布 + Before/After 滑动对比器）等
├── workflows/                       # ComfyUI API 工作流模板（studio_v23_faceswap_api.json 主引擎 + reactor 备用及短剧工作流）
├── prompts/                         # 外置 TOML 提示词库与规则包
├── docs/                            # 架构手册与 3060 自定义节点源码（docs/comfy_custom_nodes/）
└── legacy/                          # V2 短剧原型归档备份
```

---

## 本地快速启动（Mac 免 Docker 极速联调）

默认配置下，后端自动使用本地异步 SQLite + 本地文件存储直连局域网 `192.168.1.250:8188`（RTX 3060 ComfyUI），无需启动 Docker 即可完整体验真机换脸：

```bash
# 1. 启动后端 API（默认监听 8000 端口）
uv sync --directory backend
uv run --directory backend uvicorn app.main:app --reload --port 8000

# 2. 另开终端启动前端开发服（默认监听 5173 端口，自动代理 /api 至 8000）
npm --prefix frontend install
npm --prefix frontend run dev
```

浏览器打开 `http://127.0.0.1:5173` 即可使用。

> 若需在本机完整模拟 PostgreSQL + Redis ARQ + MinIO 分布式中间件环境，可执行 `docker compose -f docker-compose.dev.yml up -d`，并在 `.env` 中填入对应连接串后再分别启动 `uvicorn` 与 `uv run --directory backend arq app.worker.WorkerSettings`。

---

## Dev 服务器（`192.168.1.11`）部署说明

项目编排已接入服务器现有的 `postgres_default`（复用 `postgres`）与 `middleware_default`（复用 `middleware-redis` 及 `nginx-proxy`），仅新增私有对象存储容器 `comfy-studio-minio`：

```bash
# 1. 在现有 Postgres 容器中创建数据库（仅首次需要）
ssh dev 'docker exec postgres psql -U admin -c "CREATE DATABASE comfy_studio;"'

# 2. 在服务器项目目录配置 .env
#    DATABASE_URL=postgresql+asyncpg://admin:<密码>@postgres:5432/comfy_studio
#    REDIS_URL=redis://middleware-redis:6379/2
#    STORAGE_BACKEND=s3
#    LAN_COMFYUI_URL=http://192.168.1.250:8188

# 3. 构建并启动容器组（Web 容器名为 comfy-studio，监听 80 端口）
ssh dev 'cd ~/project/comfy-studio && docker compose up -d --build'
```

---

## 质量检查与自动化测试

```bash
# 后端代码规范、数据库迁移往返测试与平台端到端单测
uv run --directory backend ruff check app alembic tests
uv run --directory backend pytest -v

# 前端 ESLint、TypeScript 严格类型检查与生产构建
npm --prefix frontend run lint
npm --prefix frontend run build
```
