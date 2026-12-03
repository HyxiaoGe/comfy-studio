# Comfy Studio V2 —「导演极简工作台 + Function Calling 导演 Agent + 云算力看门狗」实施规格书

> **文档状态**：已通过 `/grill-me` 与产品负责人（Sean）逐项对齐锁定  
> **适用代码库**：`/Users/sean/code/comfy-studio`  
> **新对话启动指令（可直接复制给编码模型）**：  
> `请先完整阅读 docs/DIRECTOR_V2_SPEC.md，理解全部 6 项锁定决策与底层避坑铁律，先执行 /plan 制定实施计划，再按 Phase 1 → Phase 4 顺序编码落地并通过每阶段自测（暂不 push，留待验收或按用户指示部署）。`

---

## 1. 背景与核心目标

在制作《胡同煎饼奇遇》第 1、2 集的过程中，虽然底层 **MiniMax H3 Ref2VA（多角色锁脸 + 原声克隆口型 + 768p 原生高清）** 与 **FFmpeg 字幕/混音合成** 管线已经跑出电影剧照级效果，但创作流程仍存在明显的**“工程师代劳”断层**：
- 分镜卡片直接暴露大段英文 `prompt`、`video_prompt` 与 `[Character 1] -> [Character 3]` 标记，非技术导演不敢手改；
- 角色头像、干净原声切片、道具音效（如叮叮叔的黄铜按铃）缺乏跨项目复用的数据库资产层；
- 单镜返工（如“第 5 镜台词被截断加到 6 秒，让他拍一下桌子”、“叠清脆一点的铜铃声”）缺少 Function Calling 级别的内置导演 Agent；
- 本地 RTX 3060 与云端 AutoDL RTX 4090 的切换及闲置断电仍依赖人工脚本。

**本次升级的核心目标**：把创作者角色彻底回归为**「只看中文、做选择题、提审片意见的导演」**，将提示词编译、资产复用、单镜返工、混音、云端 4090 开关机与闲置断电全部内化为 Comfy Studio 的原生能力。

---

## 2. 已锁定的 6 项核心设计决策（严禁偏离）

1. **工作台整体交互形态**：
   - 采用 **「左侧分镜/视频画布 + 右侧可折叠常驻『导演助手』侧边栏 + 单镜底部快捷中文返工框」**。
   - 保留现有直观的 `Step 1 剧本 → Step 2 视频 → Step 3 成片` 可视化画布，同时允许随时在右侧与导演 Agent 多轮对话指挥全局，或在任意单镜卡片下直接输入一句中文批注返工。
2. **分镜卡片默认纯中文化**：
   - 卡片默认只展示：**① 出场演员头像标签、② 中文画面与动作描述（`sceneZh`）、③ 可视化角色对白选择（说话人 → 听话人 + 台词 + 中文字幕）、④ 秒数与运镜**。
   - 底层英文 `prompt` 与 `videoPrompt` 默认收进「高级：底层英文提示词」折叠面板；当用户修改了中文画面或对白后，支持自动同步编译底层英文提示词。
3. **导演 Agent 算力执行护栏（分级确认）**：
   - **免确认直接执行**：改剧本、选演员、增删镜头、叠加音效、合成最终成片，以及用户在**单镜快捷返工框**明确点击「改戏重拍」（且无需冷启动唤醒已关机的云端付费 4090）时，直接自动执行。
   - **弹确认卡后执行**：凡涉及 **批量多镜生视频（≥2 镜）** 或 **需要开机唤醒处于关机状态的云端付费 4090** 时，除非用户当轮原话已明确下达直接开拍指令（如“直接开拍”、“直接开 4090 跑出来”），否则 Agent 先完成剧本修改并在聊天流返回一张 **「一键开拍确认卡（含涉及镜号、目标显卡、预估耗时与预估费用 ¥）」**，用户点击确认后再提交显卡任务。
4. **全局「剧组资产库（演员库 & 音效库）」自助建档**：
   - 元数据存入现有 SQLite（`outputs/studio.db` 的 `actors` 与 `sfx_assets` 表），媒体文件独立存放在受保护目录 `outputs/assets/{actors,sfx}/`（与临时生图/生视频目录物理隔离，防清理误删）。
   - 启动时自动预置现有 4 位演员（`老白`、`小粉`、`图库`、`叮叮叔`）与 `黄铜按铃` 音效（仓库已内置种子文件 `presets/sfx/brass_bell.wav`）。
   - 新建演员弹窗除支持直接传图/传音频外，**必须支持直接拖入一段影视视频（MP4/MOV）**：在前端内嵌播放器选一帧一键截取定妆照 + 选 8~12 秒区间自动降噪（复用 `extract_clean_voice_sample`）提取原声切片，并填写角色人设口癖备注（`persona`）。
5. **双模算力切换与 15 分钟闲置看门狗**：
   - 支持 **本地 RTX 3060（默认 `http://192.168.1.250:8188`）** + **AutoDL 云端 4090**。
   - AutoDL 云端同时支持：① **容器实例 Pro OpenAPI**（配置 Token + `pro-xxx` 实例 ID 后支持全自动 `power_on` / `power_off` + 自动拉起 SSH 隧道）；② **普通实例快捷 SSH 模式**（在顶栏粘贴 `ssh -p <PORT> root@<HOST>` 一键连隧道切流）。
   - 内置 **默认 15 分钟（900 秒）闲置自动关机看门狗**：云端模式下只要任务队列空闲满 15 分钟，自动断开隧道切回本地 3060，并对云端执行关机（Pro 实例调 `power_off` API，普通实例执行远程 `shutdown -h now`）；顶栏实时显示倒计时胶囊并提供「立即关机」与「+15 分钟」按钮。
6. **分阶段落地、对话持久化与模型配置**：
   - 严格按 **Phase 1 → Phase 2 → Phase 3 → Phase 4** 顺序模块化实现。
   - 右侧导演 Agent 聊天记录按 `project_id` 持久化进 `studio.db`（`agent_messages` 表）。
   - Agent 模型默认复用 `.env` 现有的 DeepSeek 配置（`DEEPSEEK_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`），同时预留 `AGENT_API_KEY` / `AGENT_BASE_URL` / `AGENT_MODEL` 独立环境变量覆盖能力。

---

## 3. 架构约束与绝对不可破坏的底层避坑铁律

在动手修改任何代码前，请务必遵守以下项目现有约束与实测踩坑结论：

### 3.1 工程与部署约束
1. **后端依赖管理（已取代原「零 pip 依赖」铁律，2026-12 起）**：
   - 后端运行在 dev 服务器 Python 3.12 的项目内 `.venv`，依赖统一登记在 `requirements.txt` 并锁定版本，由 `.github/workflows/deploy.yml` 自动安装；最低支持 Python 3.11（可直接使用标准库 `tomllib`）。
   - 后端早已不再运行于 ComfyUI 便携版自带的 Python，ComfyUI 仅通过 HTTP 调用，因此允许按需引入第三方库。
   - 引入原则：只引入直接解决具体问题的小库（如 pydantic 校验 LLM 结构化输出），不引入 LangChain 一类重型框架；新增依赖需在提交说明中写明用途。
2. **静态路由命名避撞铁律（极其重要！）**：
   - 前端 Vite 构建输出到 `web/dist/`，其编译产物自带 `/assets/*.js` 与 `/assets/*.css` 路由。
   - **严禁**将演员/音效媒体静态路由挂载在 `/assets/` 下！必须统一挂载为 **`/studio-assets/actors/<filename>`** 与 **`/studio-assets/sfx/<filename>`**（临时源媒体为 `/studio-assets/staging/<filename>`），并同步在 `frontend/vite.config.js` 的 `server.proxy` 中加入 `'/studio-assets': 'http://127.0.0.1:8899'`。
3. **前端技术栈约定**：
   - React 19 + Vite + Tailwind CSS v4 + `lucide-react` 图标库，保持现有深色电影工作台视觉风格（`bg-[#090d14]` / `bg-[#0d1320]` / `border-slate-800`）。

### 3.2 MiniMax H3 Ref2VA 提示词与音画编译铁律

> **2026-12 更新**：以下铁律的文本与正则已迁到 `prompts/`（见 `prompts/README.md`）。第 5 条（`crepe` / 摊位锚点）只属于《胡同煎饼》，已移入规则包 `prompts/packs/hutong_jianbing.toml`，只对启用该规则包的项目生效，代码里不再有 `STALL_GRIDDLE_RE`。
所有由 `core/llm_client.py` 或 `core/director_agent.py` 生成/改写的底层英文 `prompt`、`video_prompt`、`dialogue` 必须严格满足：
1. **参考图优先（Reference-First）**：
   - 凡已绑定项目角色参考图（`[Character 1]` .. `[Character 5]`），`prefix` 只写摄影机、胶片、光影与色调；`prompt` 中严禁捏造与参考图冲突的外貌服饰词，一律用 `[Character N]` 指代角色并写明具体背景建筑环境（特写也必须写明背景，防止参考图底色渗入）。
2. **对话视线语法**：
   - 两人互动对白优先采用 `[Character A] -> [Character B]: 台词` 格式（`core/video_runner.py` 的 `plan_h3_shot_dialogue` 会自动将其编译为朝向对方的侧脸/半侧脸眼神交流，杜绝盯看镜头）。
3. **同框无声角色的动作保留**：
   - 当某镜头有角色说话、同时另一同框角色只做动作不说话（例如图库说话时 `[Character 4]` 叮叮叔狂按铜铃），必须将该无声角色的动作明确写进 `video_prompt`（`video_runner.py` 会通过 `act_subj` 保留其肢体表演）。
4. **环境音效通道纯净度**：
   - `video_prompt` 末尾的 `Audio: ...` 只允许写纯物理环境音与动作 Foley（如 `crisp metallic brass desk bell ringing, courtyard breeze`），**严禁**写 `speech`、`dialogue`、`chatter`、`murmur` 或 `no speech`（`video_runner.py` 已有清洗逻辑，源头生成也需保持干净）。
5. **严禁误触街头摊位正则（`STALL_GRIDDLE_RE` 陷阱）**：
   - `core/video_runner.py` 中定义了 `STALL_GRIDDLE_RE`，一旦英文提示词出现单词 `"crepe"`、`griddle`、`street stall` 等词，会自动注入街头铁板摊位锚定描述。因此**非摊位场景（如四合院、室内、律所）提到煎饼时，英文一律写 `crispy golden Beijing jianbing`，严禁写 `crepe`**！
6. **单镜词数与秒数自动防截断**：
   - 英文对白约 `2.3 ~ 2.6 词/秒`（中文对白约 `3.2 ~ 3.8 字/秒`）：5 秒镜英文对白建议 ≤12 词；若单镜包含两人接话或英文达 13~18 词，编译器/Agent 应自动将 `duration` 设为 `6` 或 `7` 秒，避免尾音被生硬切断。
7. **保留现有核心管线函数签名兼容**：
   - 不要破坏 `core/video_runner.py` 中的 `select_shot_active_refs`、`plan_h3_shot_dialogue`、`_resolve_h3_native_canvas`、`build_ref2v_workflow` 以及 `core/comfy_client.py` 中的 `probe_comfy_capabilities`。

---

## 4. 分阶段详细实施规格（Phase 1 → Phase 4）

---

### Phase 1：全局剧组资产库（演员库 `actors` + 音效库 `sfx_assets` + 视频自助提取）

#### 1.1 目录结构与 SQLite 表设计（`core/storage.py`）
- 新增受保护媒体目录（在 `server.py` 启动时自动创建）：
  - `outputs/assets/actors/`：存放演员头像（`.webp`/`.png`/`.jpg`）与原声切片（`.wav`）
  - `outputs/assets/sfx/`：存放音效库音频（`.wav`/`.mp3`）
  - `outputs/assets/_staging/`：存放用户拖入用于在线截帧/截音色的临时源视频（定期清理超过 24 小时的临时文件）
- 在 `StudioStorage._init_schema()` 中幂等创建以下表：
  ```sql
  CREATE TABLE IF NOT EXISTS actors (
      id TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      persona TEXT NOT NULL DEFAULT '',
      image_filename TEXT NOT NULL DEFAULT '',
      audio_filename TEXT NOT NULL DEFAULT '',
      audio_duration REAL NOT NULL DEFAULT 0.0,
      tags_json TEXT NOT NULL DEFAULT '[]',
      created_at REAL NOT NULL,
      updated_at REAL NOT NULL
  );

  CREATE TABLE IF NOT EXISTS sfx_assets (
      id TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      category TEXT NOT NULL DEFAULT 'prop',
      description TEXT NOT NULL DEFAULT '',
      filename TEXT NOT NULL,
      duration REAL NOT NULL DEFAULT 0.0,
      default_volume REAL NOT NULL DEFAULT 1.35,
      created_at REAL NOT NULL
  );
  ```

#### 1.2 启动自动种子迁移（Auto-Seeding）
在服务启动初始化存储后执行一次幂等种子检查：
1. 若 `sfx_assets` 表为空且仓库存在 `presets/sfx/` 下的电影原声种子文件：
   - 复制 `presets/sfx/brass_bell.wav` → `outputs/assets/sfx/brass_bell.wav`，插入记录 `id="sfx_brass_bell"`, `name="叮叮叔原声按铃（单次）"`, `category="prop"`, `description="《绝命毒师》叮叮叔 3120Hz 高频清脆银铜按铃单声（适合按指定间隔连点混音）"`, `default_volume=1.35`；
   - 复制 `presets/sfx/hector_bell_rapid.wav` → `outputs/assets/sfx/hector_bell_rapid.wav`，插入记录 `id="sfx_hector_bell_rapid"`, `name="叮叮叔原声急促连按"`, `category="prop"`, `description="《绝命毒师》叮叮叔原片连续狂按桌面铃铛实录（已滤除低频背景配乐与人声）"`, `default_volume=1.30`。
2. 若 `actors` 表为空，检查 `outputs/images/` 与 `outputs/audio/` 下是否存在已制作好的角色文件，若存在则复制到 `outputs/assets/actors/` 并自动入库（本地开发环境若无对应图片则跳过，不报错；`dev` 服务器上这 4 套文件均已存在）：
   - `老白`：`BB-S5B-Walt-590_dd178cfd.webp` + `walt_ref.wav`（`persona`: `"沉稳冷峻、说话克制严谨、冷幽默权威感（Walter White / Heisenberg 风格）"`）
   - `小粉`：`Jesse_Season_5B_41ed9fda.webp` + `jesse_ref.wav`（`persona`: `"美式街头青年口吻，常带 Yo / man，情绪直率外放（Jesse Pinkman 风格）"`）
   - `图库`：`Tuco_Salamanca.webp` + `tuco_ref.wav`（`persona`: `"暴躁神经质、极度亢奋易怒、口头禅 Tight! Tight! Tight!（Tuco Salamanca 风格）"`）
   - `叮叮叔`：`TioSalamanca.webp` + 无语音（`persona`: `"坐轮椅的倔强老人，从不开口说话，只靠瞪眼撇嘴和狂按桌上的黄铜铃表达警告或催促（Hector Tio Salamanca）"`）
3. **路径解析向下兼容**：在 `server.py` 查找项目 `ref_images` 的图片和音频本地文件时，编写统一辅助函数 `resolve_ref_image_path(filename)` 与 `resolve_ref_audio_path(filename)`，依次查找 `outputs/assets/actors/<filename>` → `outputs/images/<filename>`（音频查找 `outputs/assets/actors/<filename>` → `outputs/audio/<filename>`），确保旧项目和演员库项目 100% 互通。

#### 1.3 Phase 1 后端 API
- `GET /api/actors`：返回全部演员列表（含 `imageUrl: "/studio-assets/actors/..."`、`audioUrl`）。
- `POST /api/actors`：创建或更新演员（支持直接传已提取好的 `image_filename` / `audio_filename` 或 base64 上传）。
- `DELETE /api/actors/<actor_id>`：删除演员记录。
- `POST /api/actors/stage-media`：上传一段源视频/音频（支持 `multipart/form-data` 或原始二进制流 + `X-Filename` 请求头，最大支持 150MB 局域网直传），保存到 `outputs/assets/_staging/`，用 `probe_media_info` 返回 `{stagedFilename, mediaUrl, duration, width, height, hasAudio}`。
- `POST /api/actors/extract-from-media`：
  - 入参：`{staged_filename, extract_frame: true/false, frame_sec: 3.2, extract_audio: true/false, audio_start_sec: 5.0, audio_duration_sec: 10.0, denoise: true}`；
  - 若 `extract_frame=True`：调 `ffmpeg -ss <frame_sec> -i <src> -frames:v 1 -q:v 2` 导出高清定妆照至 `outputs/assets/actors/`；
  - 若 `extract_audio=True`：直接调用 `core.ffmpeg_composer.extract_clean_voice_sample` 导出 24kHz 单声道降噪标准人声至 `outputs/assets/actors/`；
  - 返回 `{imageFilename, imageUrl, audioFilename, audioUrl, audioDuration}`。
- `GET /api/sfx`、`POST /api/sfx`、`DELETE /api/sfx/<sfx_id>`：音效库增删查。
- `POST /api/shots/mix-sfx`：
  - 入参：`{project_id, shot_uid, sfx_id, mode: "auto_avoid_speech" | "timestamps", timestamps_ms: [180, 390], volume: 1.55}`；
  - 读取该镜当前 `videoFilename`（首次混音前自动备份一份干净原片 `<stem>__raw.mp4` 以便反复重混不叠脏！每次混音始终基于 `__raw.mp4` 为底片混入音效），当 `mode="auto_avoid_speech"` 时按 100ms 窗口计算原音轨 RMS，自动在片头低能量区与片尾台词结束后的安静间隙放置清脆音效点并使用 `amix=...:normalize=0,alimiter=limit=0.95` 无损拷贝视频流重封装，更新文件 mtime 并自动重刷该镜 `_sub_cache` 字幕预览缓存。

#### 1.4 Phase 1 前端组件
- 新增 `frontend/src/components/AssetLibraryModal.jsx`（在 `TopBar` 右侧新增 `🎭 剧组资产库` 入口按钮）：
  - **Tab 1「演员库」**：网格展示所有演员卡片（头像、名字、原声试听按钮、人设口癖摘要、一键加入当前项目按钮）；点击「+ 新建演员」支持：① 直接上传图片+音频；② **「从影视片段一键提取」**：拖入 MP4 后出现 `<video>` 预览器，拖动画面点 `📸 截取当前画面做头像`，设置起止秒数（或点 `设为起点`）点 `🎙️ 降噪提取 10s 原声` 并可当场试听，填好名字和人设保存入库。
  - **Tab 2「音效库」**：列表展示内置与上传的音效（试听、上传新 WAV/MP3、删除）。
- 在 `StepOneScript.jsx` 的角色参考面板顶部增加 **「从演员库快速选角」** 一排头像胶囊：点选即可将该演员（含头像、音色、`actorId`、`persona`）挂载/移除出当前项目的 `refImages`（上限 5 人）。

---

### Phase 2：云端算力管理器与 15 分钟闲置看门狗（`core/gpu_manager.py`）

#### 2.1 动态端点与配置存储
- 在 `studio.db` 增加键值配置表 `studio_settings (key TEXT PRIMARY KEY, value TEXT, updated_at REAL)`，用于持久化算力配置（优先读取 UI 保存值，未设置时回退 `.env`）：
  - `local_comfyui_url`（默认取 `.env` 的 `LOCAL_COMFYUI_URL` 或 `http://192.168.1.250:8188`）
  - `autodl_mode`：`"pro_api"` | `"manual_ssh"`
  - `autodl_api_token`（取 `.env` `AUTODL_API_TOKEN` 或 UI 配置，接口返回前端时脱敏为 `****abcd`）
  - `autodl_pro_instance_uuid`（如 `pro-xxxxxxxx`）
  - `autodl_ssh_host`、`autodl_ssh_port`、`autodl_ssh_user`（默认 `root`，支持直接解析形如 `ssh -p 28670 root@connect.nmb1.seetacloud.com` 的整行粘贴字符串！）
  - `autodl_remote_start_cmd`（默认 `/opt/comfy_h3/ensure_comfy.sh`）
  - `idle_timeout_sec`（默认 `900`，即 15 分钟）
- 将 `server.py` 中所有引用静态全局变量 `COMFYUI` 的地方统一替换为 `gpu_mgr.get_comfyui_url()`，实现**进程内零重启毫秒级热切流**。

#### 2.2 AutoDL 容器实例 Pro API 与 SSH 隧道管理
`GpuManager`（线程安全单例）负责：
1. **Pro 实例唤醒（`wake_autodl_pro`）**：
   - 调用 `POST https://api.autodl.com/api/v1/dev/instance/pro/power_on`（Headers: `Authorization: <token>`, `Content-Type: application/json`，Body: `{"instance_uuid": uuid, "payload": "gpu"}`）；
   - 轮询 `POST https://api.autodl.com/api/v1/dev/instance/pro/list`（或 `snapshot`）直到状态变为 `running` 并提取动态分配的 `ssh_domain`（或 host）与 `ssh_port`；
2. **远程拉起 ComfyUI + 本机 SSH 隧道**：
   - 执行 `ssh -p <port> -o StrictHostKeyChecking=accept-new -o ConnectTimeout=12 root@<host> "/opt/comfy_h3/ensure_comfy.sh"`；
   - 由 Python `subprocess.Popen` 托管本机隧道进程：`ssh -N -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=20 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes -L 127.0.0.1:18188:127.0.0.1:8188 -p <port> root@<host>`（切换前先安全终止旧隧道子进程，并清理可能残留的 `18188` 端口监听）；
   - 轮询 `http://127.0.0.1:18188/system_stats` 成功后，将活跃端点切至 `http://127.0.0.1:18188`，刷新 `probe_comfy_capabilities` 缓存（此时 `vram_gb >= 20` 自动激活 `h3_megapixels = 1.0` 原生 `1344×768`），并重置 `last_active_ts = time.time()`。
3. **15 分钟闲置自动断电看门狗（后台 `daemon=True` 线程，每 15 秒巡检）**：
   - 活跃续期条件：只要 `jobs` 中有任何处于 `queued` 或 `running` 状态的本地/隧道 ComfyUI 任务，每次巡检均将 `last_active_ts` 刷新为当前时间；任务刚完成瞬间也刷新一次 `last_active_ts`。
   - 触发关机条件：`active_target == "autodl"` 且无活跃任务且 `time.time() - last_active_ts >= idle_timeout_sec`：
     - 第一步：先将 `active_target` 切回 `"local"`（`local_comfyui_url`），确保新请求不会打向正在关机的云端；
     - 第二步：若是 `pro_api` 模式，终止隧道并调用 `POST https://api.autodl.com/api/v1/dev/instance/pro/power_off`；若是 `manual_ssh` 模式，先通过 SSH 发送 `ssh -o ConnectTimeout=6 -p <port> root@<host> "nohup shutdown -h now >/dev/null 2>&1 &"`，再终止本机隧道进程！
     - 记录一条关机事件日志供前端 Toast / 状态栏展示（“云端 4090 已闲置满 15 分钟，自动安全关机停费并切回本地 3060”）。

#### 2.3 Phase 2 后端 API 与顶栏 UI
- 新增 API：
  - `GET /api/gpu/status`（同时合并关键字段到 `GET /api/health`）：返回 `{activeTarget, powerState, comfyuiUrl, gpuName, vramGb, h3Megapixels, idleTimeoutSec, idleRemainingSec, autodlMode, autodlConfigured, sshCommandHint, lastEvent}`
  - `POST /api/gpu/config`：保存算力配置与超时时间（支持直接传入整条 `ssh_command` 自动正则提取 `port` 与 `user@host`）
  - `POST /api/gpu/switch`：`{target: "local" | "autodl", ssh_command?: "..."}`（异步启动唤醒流程或同步快切，前端可轮询 `powerState: "booting" -> "online"`）
  - `POST /api/gpu/extend-idle`：`{add_seconds: 900}`（一键延长 15 分钟）
  - `POST /api/gpu/shutdown`：立即关停云端 4090 并切回本地 3060。
- 前端 `TopBar.jsx` 升级：
  - 将原静态状态徽标升级为可点击的 **`GpuControlPopover.jsx`**：
    - 本地模式显示：`🏠 本地 3060 · 480p`；
    - 云端唤醒中显示：`⏳ 正在唤醒云端 4090…`；
    - 云端在线显示：`⚡ 云端 4090 · 768p · 14:35 后关机`；
    - 点开浮层可一键切换 `本地 3060` / `云端 4090`、粘贴新的 AutoDL SSH 登录指令（或配置 Pro Token + 实例 UUID）、点击 `[+15分钟]` 或 `[立即关机省钱]`。

---

### Phase 3：纯中文分镜卡片与底层提示词自动编译器

#### 3.1 分镜数据结构扩展（向后兼容）
在 `shot` 对象中新增轻量字段（无需改 SQLite 表结构，随 `shots_json` 自动持久化）：
- `sceneZh`（string）：纯中文画面与动作描述（例如：“午后阳光下的老北京四合院木桌旁，图库刚把冒热气的煎饼举到嘴边，坐轮椅的叮叮叔瞪大眼睛拼命狂按桌上的黄铜铃阻拦”）。
- `promptDirty`（boolean，默认 `false`）：当用户在前端手动修改了 `sceneZh` 或 `dialogue` 但尚未重编译英文 `prompt`/`videoPrompt` 时置为 `true`。
- **旧项目回退兼容**：对没有 `sceneZh` 的历史项目（如第 1、2 集），卡片展示时若 `sceneZh` 为空，可展示 `narration` 摘要或提供一键「AI 提取中文画面描述」按钮，绝不报错或白屏。

#### 3.2 大模型分镜生成与增量编译器（`core/llm_client.py`）
1. 升级 `generate_storyboard(...)`：
   - 要求大模型为每一镜额外输出 `"scene_zh"`（40~90 字的生动中文景别+人物站位+肢体动作描述），同时注入已挂载演员的 `persona` 人设口癖，使生成的台词天然贴合角色性格（如叮叮叔绝不开口说话只按铃、图库亢奋暴躁）。
2. 新增 `compile_shots_prompts(prefix, ref_images, shots, dialogue_mode="dialogue_en")` 及接口 `POST /api/llm/compile-shots`：
   - 接收需要重编译的镜头列表（包含用户手改后的 `sceneZh`、`dialogue`、`narration`、`duration`、`motion`）及项目角色槽位映射（`[Character 1]=老白` 等）；
   - 严格按照 **第 3.2 节全部 H3 铁律**，批量将中文 `sceneZh` + `dialogue` 编译为精准的英文 `prompt` 与 `video_prompt`（含物理 `Audio:` 音效、无声同框角色动作、禁写 `crepe`），并返回建议秒数 `recommended_duration`；
   - **自动编译钩子**：当用户在前端点击单镜或批量「生成视频 / 生图」时，若检测到目标镜头 `promptDirty === true`，前端（或后端 `/api/generate-video` 入口）自动先调一次 `compile_shots_prompts` 把英文提示词同步到最新再送入 ComfyUI！

#### 3.3 纯中文分镜卡片 UI（`StepOneScript.jsx` & `ShotCard.jsx`）
1. **顶部出场演员头像条**：自动根据该镜 `prompt`/`dialogue`/`sceneZh` 高亮本镜出场的演员小头像标签（点击头像可快速把某演员加入/移出该镜描述）。
2. **主编辑区（默认纯中文）**：
   - **中文画面与动作框（`sceneZh`）**：大白话中文多行自适应输入框，标签为 `🎥 画面与动作（中文）`；
   - **可视化角色对白编辑器**（在对白模式下显示）：
     - 第一行紧凑选择：`说话人下拉（无台词 / 老白 / 小粉 / 图库…）` → `对谁说下拉（不指定 / 老白 / 图库 / 叮叮叔…）`（内部自动拼装/解析 `[Character A] -> [Character B]: text`，支持单镜 1~2 轮对话切换）；
     - 台词输入框 + 底部实时字数/词数与时长匹配提示（若 5 秒镜词数超标，显示黄色小提示 `台词较长，建议点此改为 6 秒`）；
   - **底部中文字幕框（`narration`）** + **秒数 / 运镜选择**。
3. **高级折叠区**：
   - 卡片底部放置默认收起的 `<Collapsible title="高级：底层英文 Prompt（自动编译）">`，点开仍可查看或手动精修 `prompt` 与 `videoPrompt`，并提供一个 `[立即从中文重编译]` 小按钮。

---

### Phase 4：内置 Function Calling「导演 Agent」侧边栏 + 单镜快捷返工

#### 4.1 对话持久化表（`core/storage.py`）
```sql
CREATE TABLE IF NOT EXISTS agent_messages (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    role TEXT NOT NULL,           -- 'user' | 'assistant' | 'tool_summary'
    content TEXT NOT NULL DEFAULT '',
    meta_json TEXT NOT NULL DEFAULT '{}',  -- 存放 tool_calls 摘要、pending_action 确认卡数据等
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_messages_proj ON agent_messages(project_id, created_at);
```

#### 4.2 核心模块 `core/director_agent.py`
使用纯 Python 标准库实现标准 OpenAI-compatible Tool Calling 循环（最多 5 轮 `tool_calls` 迭代）：
1. **模型配置 `get_agent_llm_config()`**：
   - `api_key = os.environ.get("AGENT_API_KEY") or get_llm_config()["api_key"]`
   - `base_url = os.environ.get("AGENT_BASE_URL") or get_llm_config()["base_url"]`
   - `model = os.environ.get("AGENT_MODEL") or get_llm_config()["model"]`（默认 `deepseek-chat`）
2. **实时上下文快照注入（System Prompt）**：
   - 每次对话动态构建最新项目快照：当前项目 ID/标题/画幅/对白模式、当前算力状态（本地 3060 在线 vs 云端 4090 在线/关机）、全局演员库清单（含 ID、名字、是否有音色、人设）、全局音效库清单（含 ID、名字）、当前项目已挂载角色映射（`[Character 1..N]`）、以及全部分镜摘要（镜号、`uid`、`duration`、`sceneZh`、`dialogue`、`narration`、`videoStatus`、实际 `videoDuration`）。
   - 若请求带有 `focus_shot_index`（来自单镜底部快捷返工框），在用户消息前显式标注 `【当前聚焦镜头：第 #0X 镜 (uid=...)】`。
3. **内置 7 个标准 Function Tools**：
   - `select_project_actors(actor_ids: list[str])`：从全局演员库选取演员挂载到当前项目的 `ref_images` 并保存。
   - `generate_storyboard_script(idea: str, shot_count: int = 6, dialogue_mode: str = "dialogue_en", visual_style: str = "")`：按创意生成整集分镜（含 `sceneZh` 与编译好的英文提示词）并写入当前项目。
   - `revise_shots(updates: list[dict], add_shots: list[dict] = None, delete_shot_indices: list[int] = None)`：
     - **核心改戏工具**！对指定镜号修改 `scene_zh`、`dialogue`、`narration`、`duration`、`motion`，并由工具内部或 Agent 直接按 H3 铁律同步生成精准的新英文 `prompt` 与 `video_prompt`（确保 `promptDirty=False`），立即持久化到项目。
   - `mix_shot_sfx(shot_index: int, sfx_id: str, mode: str = "auto_avoid_speech", timestamps_ms: list[int] = None, volume: float = 1.55)`：调用 Phase 1 的无损备份混音逻辑，给指定镜叠加音效并重刷字幕预览缓存。
   - `render_shots(shot_indices: list[int], target_gpu: str = "current", reason: str = "")`：
     - **严格执行分级确认护栏**：
       - 判断是否豁免确认（满足其一即直接开跑）：① 请求带 `confirmed=True`；② 请求来自单镜「改戏并重拍」按钮（`auto_render_single=True`）且无需冷启动关机中的云端 4090；③ 仅重拍 1 个镜头、使用当前已在线显卡、且用户原话包含明确重拍动词（“重拍/重跑/重新生成”）；④ 用户本轮原话明确下达了直接批量/开机指令（正则匹配如 `直接(开拍|跑|生成|出片)|开\s*4090\s*(跑|出|生成)`）。
       - **若不满足豁免**（如批量 ≥2 镜，或目标为云端 4090 但当前处于 `off` 关机状态）：**不入队渲染**，而是返回结构化 `pending_action`：
         ```json
         {
           "type": "confirm_render",
           "shot_indices": [1, 2, 3, 4, 5, 6],
           "target_gpu": "autodl",
           "need_wake_cloud": true,
           "est_minutes": 16,
           "est_cost_rmb": 0.65,
           "summary": "唤醒云端 RTX 4090 并渲染全片 6 个 1344×768 高清镜头"
         }
         ```
       - **若满足执行条件**：如需唤醒云端则先调 `gpu_mgr.ensure_autodl_online()`，随后直接调用 `new_video_job(...)` 入队，并将对应镜头状态置为 `generating`，返回 `{job_id, queued_shots}`。
   - `compose_final_video(burn_subtitles: bool = True, transition_type: str = "fastfade", bgm_filename: str = "")`：调用 `new_compose_job` 合成全片，返回 `compose_id`。
   - `control_gpu(action: str)`：查询状态、切换本地 3060 或主动关停云端 4090。

#### 4.3 流式接口与前端组件
- 后端接口：
  - `GET /api/agent/messages?project_id=<pid>`：加载该项目历史导演对话。
  - `DELETE /api/agent/messages?project_id=<pid>`：清空当前项目对话历史。
  - `POST /api/agent/chat`：采用 **SSE（`text/event-stream`）** 实时推送事件：
    - `event: tool_start`（如 `{"tool": "revise_shots", "label": "正在修改第 #05 镜时长与拍桌动作…"}`）
    - `event: tool_done`（如 `{"tool": "revise_shots", "project_updated": true, "job_id": "..."}`——前端收到 `project_updated: true` 立即热刷新左侧画布状态；收到 `job_id` 或 `compose_id` 自动接入现有进度轮询！）
    - `event: pending_action`（推送待用户点击确认的开拍卡片数据）
    - `event: assistant_message`（推送最终中文回复并落库）
  - `POST /api/agent/confirm-action`：用户在确认卡上点击 `[🎬 确认开拍]` 后直接执行该 `pending_action` 并返回 `job_id`。
- 前端组件：
  1. 新增右侧常驻可折叠侧边栏 `frontend/src/components/DirectorSidebar.jsx`（桌面端宽约 `360px~400px`，支持一键收起成边缘悬浮按钮，小屏自动抽屉化）：
     - 顶部显示 `🎬 导演助手 Agent` + 清空对话按钮；
     - 消息流清晰展示：你的中文指令、Agent 执行过的工具步骤胶囊（如 `✅ 已修改 #05 镜 (5s→6s)`、`🔔 已混入「黄铜按铃」音效`）、**一键开拍确认卡**（显示涉及镜号、目标显卡、预估耗时与费用、`[确认开拍]` 按钮）、以及快捷灵感气泡；
     - 底部输入框支持回车发送。
  2. 单镜卡片底部内嵌 **「快捷中文返工条」**（在 `StepOneScript` 与 `StepTwoProduction` 的每张镜头卡底部）：
     - 轻量输入框：`✨ 对本镜提修改意见（例：台词没说完加到6秒 / 让他拍桌子 / 叠清脆铃声）`；
     - 右侧两个小按钮：
       - `[仅改本镜]`（发给 Agent 执行 `revise_shots` / `mix_shot_sfx`，不跑显卡）；
       - `[改戏并重拍]`（发给 Agent 改完本镜后自动触发单镜 `render_shots([idx])`，若云端已在线或用本地卡则零弹窗直接重拍，跑完自动刷新当前卡片视频预览！）。

---

## 5. `.env.example` 需同步补充的配置项说明

在 `.env.example` 末尾追加（保持全部可选，不填不影响启动）：
```ini
# 可选：导演 Agent 专用大模型覆盖（不填则默认复用上方 DEEPSEEK_API_KEY / LLM_*）
AGENT_API_KEY=
AGENT_BASE_URL=
AGENT_MODEL=

# 可选：本地与 AutoDL 云端算力管理（亦可在 Web 顶栏「算力管理」弹窗中可视化配置）
LOCAL_COMFYUI_URL=http://192.168.1.250:8188
AUTODL_API_TOKEN=
AUTODL_PRO_INSTANCE_UUID=
AUTODL_IDLE_TIMEOUT_SEC=900
```

---

## 6. 每阶段自测与最终验收清单（Verification Checklist）

实现过程中及完成后，必须逐项跑通以下自测命令与检查项：

1. **Python 语法与零外部依赖校验（与 GitHub Actions 完全一致）**：
   ```bash
   python3 -m py_compile server.py core/*.py
   ```
2. **前端生产构建零报错校验**：
   ```bash
   npm --prefix frontend run build
   ```
3. **后端自动化冒烟测试脚本（建议编写 `tests/smoke_v2.py` 并在本地临时端口跑通）**：
   - [ ] 启动服务后，`actors` 与 `sfx_assets` 表自动建表，且 `presets/sfx/brass_bell.wav` 自动入库为 `黄铜按铃`；
   - [ ] `POST /api/actors/stage-media` + `POST /api/actors/extract-from-media` 能从测试 MP4 中成功截取定妆帧与 24kHz 降噪 WAV，并能通过 `GET /studio-assets/actors/<file>` 正常访问（且不与 `web/dist/assets/*.js` 冲突！）；
   - [ ] `POST /api/shots/mix-sfx` 对测试 MP4 执行两次混音时，第二次基于 `__raw.mp4` 底片重混，音频不会重复叠加爆音；
   - [ ] `GpuManager` 支持解析 `ssh -p 28670 root@connect.nmb1.seetacloud.com` 格式，且模拟 `idle_timeout_sec=2` 时看门狗能自动触发关机回调并切回 `local_comfyui_url`；
   - [ ] 结构化对白编辑器能无损解析并生成 `[Character 3] -> [Character 4]: What is it Tio?` 格式，历史项目（如第 1、2 集无 `sceneZh` 字段）加载零报错；
   - [ ] `DirectorAgent` 分级护栏单测：单镜重拍（当前卡在线）直接返回 `job_id`；6 镜全片渲染或需唤醒关机中的云端 4090（无“直接开拍”指令）时准确返回 `pending_action` 确认卡结构而不误触显卡任务。
