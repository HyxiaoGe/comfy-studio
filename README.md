# Comfy Studio

基于 ComfyUI 的 AI 短剧分镜工作台：一句话创意 → 分镜剧本 → 角色锁脸视频（MiniMax H3 Ref2VA / 百炼万相）→ 字幕、配音、配乐合成成片。
内置导演助手 Agent、剧组资产库（演员 / 音效）和本地 3060 + 云端 AutoDL 4090 的双算力切换。

## 目录结构

```text
comfy-studio/
├── server.py              # 入口：解析参数、初始化存储与算力管理器、启动 HTTP 服务（默认端口 8899）
├── studio/                # Web 服务层
│   ├── config.py          # 路径与常量（路径会在启动时按参数重设，见文件头说明）
│   ├── state.py           # 共享状态：任务表、队列、锁、存储 / 算力管理器单例
│   ├── jobs.py            # 任务创建与对外视图
│   ├── runner.py          # 后台 worker：调用 ComfyUI / 百炼、上传下载、成片合成
│   ├── compiler.py        # 中文分镜 → 英文提示词的编译钩子、项目规则包
│   ├── assets.py          # 演员 / 音效视图、AI 定妆照与音色候选、单镜混音
│   ├── agent.py           # 导演 Agent 的服务端上下文
│   ├── health.py          # 健康检查与算力状态
│   ├── common.py          # 文件名校验、素材路径解析等小工具
│   ├── http_base.py       # 路由装饰器、分发、JSON / 文件响应
│   ├── handler.py         # 组合各路由 mixin
│   └── routes/            # HTTP 接口，按业务分组（projects / jobs / llm / assets / agent / gpu / media）
├── core/                  # 引擎能力，不依赖 Web 层（可单独用于命令行）
│   ├── comfy_client.py    # ComfyUI API、能力探测、产物下载
│   ├── video_runner.py    # 视频提示词拼装（H3 / 万相）与工作流构建
│   ├── llm_client.py      # 分镜生成、增量编译、旁白、配乐建议
│   ├── director_agent.py  # 导演 Agent（function calling 循环与渲染护栏）
│   ├── prompt_lib.py      # 提示词库加载器（prompts/*.toml）
│   ├── prompt_rules.py    # 提示词确定性净化、台词时长估算
│   ├── ffmpeg_composer.py # 成片合成、字幕、混音
│   ├── gpu_manager.py     # AutoDL 开关机、SSH 隧道、闲置看门狗
│   ├── storage.py         # SQLite 存储
│   └── …                  # TTS、百炼、OSS 中转、资产库等
├── prompts/               # 提示词模板与改写规则（TOML），见 prompts/README.md
├── frontend/              # React + Vite 前端源码，构建产物输出到 web/dist/
├── web/index.html         # 旧版单文件前端（web/dist 不存在时的兜底页面）
├── workflows/             # ComfyUI 导出的 API 格式工作流
├── presets/               # 演员模板、种子音效、命令行示例清单
├── tests/                 # 单元测试、提示词快照、后端冒烟测试
├── docs/                  # 设计规格
└── outputs/               # 生成结果与 studio.db（已 gitignore）
```

## 快速开始

要求 Python 3.11+、Node.js（构建前端）和 FFmpeg。后端通过 HTTP 调用 ComfyUI，可以和 ComfyUI 不在同一台机器上。

```bash
python3 -m venv .venv                 # 本机没有 3.11+ 时可用 uv venv --python 3.12 .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env                  # 填 DeepSeek / 百炼等 Key，全部可选
npm --prefix frontend ci && npm --prefix frontend run build
.venv/bin/python server.py
```

启动后访问 `http://127.0.0.1:8899`，在顶栏「算力管理」里配置本地 ComfyUI 地址。

前端开发时可以另开 `npm --prefix frontend run dev`，Vite 会把 `/api` 等请求代理到 8899 端口。

## 测试

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pyflakes server.py studio/
.venv/bin/python -m unittest tests.test_structure tests.test_prompt_lib tests.test_prompt_snapshots tests.test_project_sync tests.test_runner   # 秒级
npm --prefix frontend run lint && npm --prefix frontend test                   # 前端 ESLint 与纯函数测试
.venv/bin/python -m tests.smoke_v2      # 后端冒烟：在临时目录启动隔离服务，约 15 秒
```

浏览器端到端测试（本机需要安装 Google Chrome，约 1 分钟；不在 CI 里跑，改前端后请在本机跑一遍）：

```bash
npm --prefix frontend run build && npm --prefix frontend run e2e
```

E2E 会在临时目录启动隔离服务、假 ComfyUI 和假大模型，覆盖项目编辑与自动保存、加删镜与排序、并发写入、步骤切换、批量出片（含单镜失败与补全）、导演助手改戏。

提示词输出有意变更时，用 `UPDATE_SNAPSHOTS=1` 重新生成快照，并在提交前检查 `tests/snapshots/` 的 diff。

## 开发约定

- **新增接口**：写进 `studio/routes/` 对应模块，用 `@get("/api/xxx")` / `@post(...)` / `@delete(...)` 装饰器注册；前缀路由加 `prefix=True`，方法接收前缀之后的部分。
- **共享状态**：`config` 里的路径、`state.store` / `state.gpu_mgr` 会在启动时重新赋值，必须写成 `config.OUT_DIR`、`state.store` 这样的属性访问，不能按名字 import。`tests/test_structure.py` 会检查这一点。
- **分层**：`core/` 不能 import `studio/`。
- **提示词**：不要在代码里写提示词句子或改写正则，放进 `prompts/`；只对某部剧成立的规则写成规则包。见 [prompts/README.md](prompts/README.md)。
- **依赖**：服务依赖写进 `requirements.txt` 并锁定版本，开发工具写进 `requirements-dev.txt`。

## 部署

推送到 `main` 后，GitHub Actions（`.github/workflows/deploy.yml`）在 dev 服务器上依次执行：建 venv、语法检查、pyflakes、单元测试，全部通过后拉取代码、构建前端，再重启 systemd 服务并检查 `/api/health`。

## 命令行工具

`core/` 下的流水线也可以脱离 Web 服务单独运行：

```bash
.venv/bin/python -m core.image_runner --images presets/kitchen_cat_images.json   # 批量生图
.venv/bin/python -m core.video_runner --shots presets/kitchen_cat_shots.json     # 批量分镜视频 + FFmpeg 拼接
```
