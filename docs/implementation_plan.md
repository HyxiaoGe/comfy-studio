# Comfy Studio V2 实施计划：导演工作台、导演 Agent 与云 GPU 看门狗

依据 `docs/DIRECTOR_V2_SPEC.md`，严格按顺序实现 Phase 1 → 4：剧组资产库、GPU 管理器与看门狗、纯中文分镜卡片与提示词编译器、Function Calling 导演 Agent 侧边栏。每个阶段结束都跑一遍自测：`py_compile`、`npm run build`、`tests/smoke_v2.py`。**全程不 push**，留给你验收。

## 调研结论（影响设计的现状）

| 发现 | 影响 |
|---|---|
| 本地是 **Python 3.9.6**，服务器用系统 python3 | 所有新代码禁止 3.10+ 语法（不用 `match`、`X \| Y` 类型标注），也不用 `cgi` 模块（3.13 已移除）。multipart 改用 `email.parser.BytesParser` 解析 |
| 运行时一共读 `COMFYUI` 全局变量约 15 处（`run_job`、`_get_comfy_caps`、`health`） | `run_job` 开头取一次 `comfy = gpu_mgr.get_comfyui_url()`，单个任务全程用同一个端点（中途切流不会导致任务跑到一半换服务器）。其余地方直接调用 getter |
| 参考图走 `OUT_DIR` 路径（`run_job`/`new_video_job`），原声走 `AUDIO_DIR` | 新增 `resolve_ref_image_path`/`resolve_ref_audio_path`，查找顺序 `assets/actors` → 旧目录；`/results/<f>` 和 `/audio/<f>` 也加同样的回退，演员库头像在旧 UI 里同样能显示 |
| 前端 `saveProjectNow`/`applyProjectRecord` 按**白名单**序列化 shot 字段 | 必须把 `sceneZh`、`promptDirty`、`sfxMix` 加进白名单，否则会被静默丢掉 |
| Agent 在服务端改项目时，前端 500ms 防抖自动保存可能把服务端改动覆盖掉 | 收到 `project_updated` 后先取消待执行的保存，再从服务端重新拉取项目 |
| `DURATION_OPTIONS` 没有 6s / 7s | 补上 6、7，防截断规则需要这两档 |
| `presets/sfx/` 下 `brass_bell.wav` 和 `hector_bell_rapid.wav` 都在 | 种子迁移可以直接跑 |

---

## User Review Required

> [!IMPORTANT]
> **AutoDL Pro OpenAPI 无法实测。** 没有 Token 和实例，`power_on`/`list`/`power_off` 按规格书给的 URL 实现，响应解析做容错（兼容 `data.list[].status`/`ssh_domain`/`ssh_port`/`proxy_host` 等多种字段名）。冒烟测试用 mock 的 HTTP 层验证状态机，真机联调要你验收时提供凭据。

> [!IMPORTANT]
> **冒烟测试不调用真实 DeepSeek。** Agent 的 tool-calling 循环和提示词编译器在测试里注入假的 LLM 函数。H3 铁律（禁用 `crepe`、Audio 里禁写 speech、按词数调整秒数）由**确定性的后处理净化器**兜底，有单测覆盖。LLM 输出质量要你在真实环境人工验收。

> [!WARNING]
> **预估费用和耗时的默认常数（都可在 `studio_settings` 里改）。** 从规格书示例「6 镜 + 唤醒 = 16 分钟 ≈ ¥0.65」反推：
> - `autodl_hourly_rmb = 2.44`
> - 4090 每镜 2.5 分钟，唤醒 1 分钟
> - 3060 每镜 6 分钟（本地不计费）

---

## Open Questions

1. **提交方式**：我计划每个 Phase 结束做一次本地 commit（共 4 个，不 push），方便你按阶段 review 或回滚。`docs/` 和 `presets/sfx/` 目前未跟踪，会一起提交。可以吗？还是希望最后只做一个 commit，或者完全不 commit？
2. **看门狗最小超时**：UI 限制最小 60 秒，后端 API 允许 ≥1 秒，供测试用。可以吗？

---

## 架构总览

```mermaid
flowchart LR
  subgraph FE["前端 React 19"]
    TB["TopBar + GpuControlPopover"]
    AL["AssetLibraryModal"]
    S1["StepOne ScriptShotCard（纯中文）"]
    S2["StepTwo ShotCard + 快捷返工条"]
    DS["DirectorSidebar（SSE）"]
  end
  subgraph BE["server.py（标准库 HTTP）"]
    API["/api/actors /api/sfx /api/shots/mix-sfx"]
    GAPI["/api/gpu/*"]
    CAPI["/api/llm/compile-shots"]
    AAPI["/api/agent/*"]
    SA["/studio-assets/{actors,sfx,staging}"]
  end
  subgraph CORE["core/"]
    ST["storage.py（+actors, sfx_assets, studio_settings, agent_messages）"]
    AS["asset_library.py（种子 / 截帧 / RMS 混音）"]
    GM["gpu_manager.py（单例 + 看门狗线程）"]
    PR["prompt_rules.py（确定性 H3 净化）"]
    LLM["llm_client.py（+scene_zh, compile_shots_prompts）"]
    DA["director_agent.py（7 tools + 护栏）"]
  end
  TB --> GAPI --> GM
  AL --> API --> AS --> ST
  S1 --> CAPI --> LLM --> PR
  DS --> AAPI --> DA
  DA -->|ctx 依赖注入| BE
```

`director_agent.py` **不 import server.py**。server.py 构造一个 `AgentContext`（一组回调：读写项目、入队渲染、合成、混音、GPU 控制、编译提示词）注入进去，冒烟测试可以直接塞假的 ctx。

---

## Proposed Changes

### Phase 1：剧组资产库

#### [MODIFY] core/storage.py
- `_init_schema()` 里幂等追加 `actors`、`sfx_assets` 两张表（规格书原样 DDL）。为了后续阶段少改一次，`studio_settings` 和 `agent_messages`（含索引）也在这里一起建。
- 新增 CRUD：`list_actors / get_actor / upsert_actor / delete_actor`，`list_sfx / get_sfx / upsert_sfx / delete_sfx`，`count_actors / count_sfx`；`get_setting / set_setting / get_all_settings`；`add_agent_message / list_agent_messages / clear_agent_messages`。

#### [NEW] core/asset_library.py
纯函数，路径都由参数传入：
- `ensure_asset_dirs(base)`：创建 `outputs/assets/{actors,sfx,_staging}`。
- `seed_assets(store, base_dir, images_dir, audio_dir)`：
  - `sfx_assets` 为空时，复制 2 个种子 wav 并插入规格书写明的 id、名称、描述、音量。时长用 `probe_media_info` 读。
  - `actors` 为空时，扫描 4 位演员的文件：存在就复制入库，缺失就跳过（叮叮叔无音频也照样入库）。
- `prune_staging(dir, max_age=86400)`：清理超过 24 小时的临时源文件，启动时和每次 stage 时各调用一次。
- `extract_still_frame(src, out, sec)`：`ffmpeg -ss <sec> -i src -frames:v 1 -q:v 2 out.jpg`。
- `compute_rms_windows(path, win_ms=100)`：ffmpeg 解码成 8 kHz 单声道 s16le，交给 `array('h')` 计算每个窗口的 RMS（纯标准库）。
- `plan_sfx_timestamps(rms, sfx_dur, video_dur)`：阈值取 `max(0.02, 中位数×0.6)`。在片头首个高能量段之前的安静区放 1 个打点，在最后一个高能量段结束 +150ms 之后、片尾之前放 1~2 个打点。全片都安静时退回固定位置 `[180, 390]`ms。
- `mix_sfx_into_video(video, sfx, timestamps_ms, volume)`：
  ```text
  首次混音：备份 <stem>__raw.mp4；之后每次都以 __raw.mp4 作为底片
  ffmpeg -i raw -i sfx ×N
    [k:a]adelay=T|T,volume=V[sk] ...
    [0:a][s1]..[sN]amix=inputs=N+1:duration=first:normalize=0,alimiter=limit=0.95[a]
    -map 0:v -c:v copy -map [a] -c:a aac -b:a 192k → 临时文件 → os.replace 覆盖原文件名
  ```
  原片没有音轨时，用 `anullsrc` 补一条静音轨后再混。

#### [MODIFY] server.py（Phase 1 部分）
- 常量 `ASSETS_DIR / ACTOR_DIR / SFX_DIR / STAGING_DIR`。`main()` 里创建目录、执行 `seed_assets`、`prune_staging`。
- `resolve_ref_image_path(fn)` / `resolve_ref_audio_path(fn)`，替换 `run_job` 和 `new_video_job` 里所有 `os.path.join(OUT_DIR|AUDIO_DIR, ref_fn)` 的写法，也包括 Kontext 分支。
- 静态路由：`/studio-assets/actors/<f>`、`/studio-assets/sfx/<f>`、`/studio-assets/staging/<f>`（支持 Range，校验 `_safe_filename`）。**不碰 `/assets/`**。
- `/results/` 和 `/audio/` 在原目录找不到文件时，回退到 `ACTOR_DIR` 查找（向下兼容）。
- API：
  - `GET/POST /api/actors`、`DELETE /api/actors/<id>`：POST 支持传文件名，或传 `image_base64` / `audio_base64` 落盘。
  - `POST /api/actors/stage-media`：
    - 原始二进制 + `X-Filename` 时，按 1MB 分块流式写盘；
    - `multipart/form-data` 时，用 `email.parser.BytesParser` 解析；
    - 上限 150MB，返回 `{stagedFilename, mediaUrl, duration, width, height, hasAudio}`。
  - `POST /api/actors/extract-from-media`：截帧走 `extract_still_frame`，提音色直接调用 `extract_clean_voice_sample`。
  - `GET/POST /api/sfx`、`DELETE /api/sfx/<id>`：POST 支持二进制上传 wav/mp3。
  - `POST /api/shots/mix-sfx`：解析项目和镜头 → 计算打点 → 混音 → `patch_project_shot`：`videoVer+1`、`sfxMix`、`videoHasAudio=True` → 同步调用 `render_subtitled_video_preview` 重刷字幕缓存。缓存键带 mtime，混音后自动失效。

#### [MODIFY] frontend/vite.config.js
`server.proxy` 加 `'/studio-assets': 'http://127.0.0.1:8899'`。

#### [NEW] frontend/src/components/AssetLibraryModal.jsx
- **Tab「演员库」**：网格卡片（头像、名字、▶ 原声试听、persona 摘要、「加入当前项目 / 已加入」按钮、删除）。
- 「+ 新建演员」面板有两种方式：
  - ① 直接上传图片 + 音频（走 stage-media 后 extract，或者图片直接 base64）；
  - ② **从影视片段一键提取**：拖入 MP4/MOV → stage-media → `<video>` 播放器 → `📸 截取当前画面做头像`（`frame_sec = currentTime`）→ 设置起止秒数（含「设为起点」按钮）→ `🎙️ 降噪提取 10s 原声` → 当场试听 → 填写名字和 persona 后保存。
- **Tab「音效库」**：列表（▶ 试听、上传 wav/mp3、删除）。

#### [MODIFY] TopBar.jsx / StepOneScript.jsx / App.jsx
- TopBar 右侧新增 `🎭 剧组资产库` 按钮。
- StepOne 角色参考面板顶部加一排「从演员库快速选角」头像胶囊，点击切换挂载或移除，上限 5 人。挂载后的 ref 结构：`{id, name, filename, audioFilename, audioDuration, actorId, persona}`。
- App 新增 `actors / sfxList` 状态与 `fetchAssets()`，提供 `toggleActorInProject(actor)`。

---

### Phase 2：云端算力管理器与 15 分钟看门狗

#### [NEW] core/gpu_manager.py
```python
class GpuManager:            # 线程安全单例：get_gpu_manager()
    def __init__(self, settings_getter, settings_setter, activity_probe,
                 http=_urllib_json, runner=subprocess, tick_sec=15.0): ...
    # 状态：active_target("local"|"autodl"), power_state("off"|"booting"|"online"|"stopping"),
    #       last_active_ts, last_event{ts,level,text}, tunnel_proc, autodl_host/port/user
    def get_comfyui_url(self) -> str
    def config_view(self) -> dict          # token 脱敏为 ****abcd
    def update_config(self, data) -> dict  # 支持传整行 ssh_command
    def switch(self, target, ssh_command=None, async_=True)
    def ensure_autodl_online(self, timeout=600) -> bool   # 阻塞：唤醒 → 远程拉起 → 隧道 → 探测
    def shutdown_cloud(self, reason="manual")             # 先切回 local，再关机，最后断隧道
    def extend_idle(self, add_seconds=900)
    def touch_activity(self)
    def status(self, caps=None) -> dict
    def start_watchdog(self) / _watchdog_tick(self)       # daemon 线程，每 15s 巡检
def parse_ssh_command(text) -> {"host","port","user"}    # 正则：ssh -p 28670 root@connect.nmb1.seetacloud.com
```
- **Pro 模式**：
  - `POST .../pro/power_on`，headers `Authorization: <token>`，body `{"instance_uuid":..., "payload":"gpu"}`；
  - 每 5 秒轮询 `.../pro/list`，直到状态为 running，取出 ssh 主机和端口；
  - 然后执行 `ssh ... "/opt/comfy_h3/ensure_comfy.sh"`。
- **隧道**：
  - 用 `Popen` 托管 `ssh -N -L 127.0.0.1:18188:127.0.0.1:8188 ...`，参数与规格书一致；
  - 启动前先 terminate 旧隧道。如果 `lsof -ti tcp:18188` 发现残留进程，**只 kill 进程名包含 `ssh` 的那些**；
  - 轮询 `http://127.0.0.1:18188/system_stats` 成功后切流，然后回调 `on_endpoint_changed`（server 会强制刷新 caps 缓存）。
- **看门狗**：`activity_probe()` 返回 True（jobs 里有 queued/running 且 provider 不是 bailian 的任务）就续期。满足 `active_target=="autodl"` 且空闲时间 ≥ `idle_timeout_sec` 时：
  1. 切回 local；
  2. Pro 模式先断隧道再调 `power_off`；manual 模式先发 `ssh ... "nohup shutdown -h now ..."` 再断隧道；
  3. 记录 `last_event`：「云端 4090 已闲置满 15 分钟，自动安全关机停费并切回本地 3060」。
- 测试友好：`http`、`runner`、`tick_sec` 都可以注入。

#### [MODIFY] server.py（Phase 2 部分）
- 全局 `gpu_mgr`。`COMFYUI` 全部替换成 `gpu_mgr.get_comfyui_url()`。`--comfyui` 参数和 `COMFYUI_URL` 环境变量继续作为 `local_comfyui_url` 的最低优先级回退。
- `run_job` 结束时，在 `finally` 里调用 `gpu_mgr.touch_activity()`。
- `health()` 合并 GPU 关键字段，`comfyui_url` 改为读动态值。
- 新增 API：`GET /api/gpu/status`；`POST /api/gpu/config | switch | extend-idle | shutdown`。

#### [NEW] frontend/src/components/GpuControlPopover.jsx；[MODIFY] TopBar.jsx
- 状态胶囊按状态显示三种文案：`🏠 本地 3060 · 480p` / `⏳ 正在唤醒云端 4090…` / `⚡ 云端 4090 · 768p · 14:35 后关机`。倒计时每秒本地递减，每 8 秒用 health 校准一次。
- 浮层内容：切换本地/云端、模式切换（Pro API / 快捷 SSH）、粘贴 SSH 指令、填 Token 和 UUID、空闲超时设置、`[+15分钟]`、`[立即关机省钱]`，以及最近事件。新的 `lastEvent` 弹 Toast。

---

### Phase 3：纯中文分镜卡片与提示词编译器

#### [NEW] core/prompt_rules.py（确定性 H3 净化，带单测）
- `sanitize_audio_clause(vp)`：从 `Audio:` 段删除 speech/dialogue/chatter/murmur/no speech。删空了就补 `ambient room tone`。
- `fix_crepe(text, scene_zh)`：场景中文里不含「摊/摊位/铁板/街边/路边」时，把 `crepe(s)` 换成 `crispy golden Beijing jianbing`，并去掉 `griddle`、`street stall`。
- `count_dialogue_load(dialogue)`：返回英文词数、中文字数和对话轮数。
- `recommend_duration(dialogue, current)`：英文 ≤12 词 → 5s，13~15 → 6s，16~18 → 7s，>18 → 8s；中文按每秒 3.4 字折算；两人接话至少 6s。结果只增不减，上限 10s。
- `enforce_h3_rules(shot, ref_slots)`：组合上面几条，另外把 prompt 里出现的演员中文名替换成 `[Character N]`。

#### [MODIFY] core/llm_client.py
- `generate_storyboard(..., ref_images)`：
  - shot schema 加 `"scene_zh"`（40~90 字），返回值带 `scene_zh`；
  - `ref_slots` 带上 `persona`，注入 system prompt，例如「叮叮叔从不开口只按铃」；
  - 现有规则里补充 `->` 视线语法、无声同框角色动作写进 video_prompt、禁用 crepe、词数与秒数对照。
  - 函数签名只追加可选参数，保持兼容。
- 新增 `compile_shots_prompts(prefix, ref_images, shots, dialogue_mode="dialogue_en", llm_call=None)`：
  - 一次 LLM 调用批量编译，输出 `[{prompt, video_prompt, dialogue, recommended_duration}]`；
  - 结果再经过 `enforce_h3_rules` 净化；
  - `llm_call` 可注入，方便测试。
- 抽出共用的 `_chat_json(messages, ...)`，减少 3 份重复的 urllib 代码。

#### [MODIFY] server.py（Phase 3 部分）
- `POST /api/llm/compile-shots`：入参 `{project_id?, prefix, ref_images, dialogue_mode, shots:[{uid, scene_zh, dialogue, narration, duration, motion, prompt, video_prompt}]}`。传了 `project_id` 时把结果直接 patch 进项目（`promptDirty=false`，duration 取 max）。
- **自动编译钩子（后端统一做）**：`/api/generate-video` 和 `/api/generate` 收到的 shot 里如果有 `prompt_dirty: true` 且 LLM 已配置，先编译再入队，响应里附带 `compiled_shots`，前端据此同步本地状态。Agent 的 `render_shots` 复用同一个辅助函数 `_compile_dirty_shots()`。

#### [NEW] frontend/src/data/dialogue.js
- `parseDialogue(text, refs)` → `[{speaker:N|null, target:N|null, text}]`，支持 `|` 分隔、`->` 和 `→`。
- `serializeDialogue(turns)` → `[Character A] -> [Character B]: text | ...`。
- `estimateLoad(text, lang)`：前端版本的词数和时长提示，与 Python 规则一致。

#### [NEW] frontend/src/components/ShotZhEditor.jsx（StepOne 与 StepTwo 共用）
- **出场演员头像条**：根据 prompt、dialogue、sceneZh 里出现的 `[Character N]` 或中文名高亮。点击头像会在 sceneZh 中追加或移除该演员名，并标记 dirty。
- `🎥 画面与动作（中文）`：AutoGrowTextarea 绑定 `sceneZh`。旧项目这里为空时，显示 narration 摘要作为占位，并提供「AI 提取中文画面描述」按钮（调用 compile-shots 的反向模式 `mode:"extract_zh"`）。
- **可视化对白编辑器**：每一轮是「说话人下拉 → 对谁说下拉 + 台词框」，最多 2 轮，可增删。底部显示实时词数和时长提示；超标时出现黄色提示「台词较长，建议点此改为 6 秒」。
- 中文字幕框（narration）、秒数和运镜选择。
- `<Collapsible title="高级：底层英文 Prompt（自动编译）">`：可编辑 prompt 和 videoPrompt，带 `[立即从中文重编译]` 按钮。`promptDirty` 时显示琥珀色「待重编译」徽标。

#### [MODIFY] StepOneScript.jsx / ShotCard.jsx / App.jsx / presets.js
- StepOne 的 `ScriptShotCard` 主体换成 `ShotZhEditor`。ShotCard 列表视图的右侧编辑区也换成它（compact 变体），原来的英文绘图词和视频动作移到高级折叠区。网格视图不变。
- App 新增 `updateShotSceneZh`。`updateShotDialogue` 和 `updateShotSceneZh` 会设置 `promptDirty=true`；白名单补齐新字段；单镜和批量提交时都带上 `prompt_dirty/scene_zh`，并把返回的 `compiled_shots` 应用回状态。
- `DURATION_OPTIONS` 增加 6s、7s。

---

### Phase 4：导演 Agent 侧边栏与单镜快捷返工

#### [NEW] core/director_agent.py
```python
def get_agent_llm_config(): ...              # AGENT_* 优先，其次 get_llm_config()
DIRECT_RE = re.compile(r"直接(开拍|跑|生成|出片)|开\s*4090\s*(跑|出|生成)")
RESHOOT_RE = re.compile(r"重拍|重跑|重新生成")
def evaluate_render_guard(shot_indices, target_gpu, gpu_status, user_text,
                          confirmed=False, auto_render_single=False) -> dict
    # → {"allowed": bool, "need_wake": bool, "target": "local"|"autodl", "reason": str}
def estimate_render(shot_count, target, need_wake, settings) -> (minutes, rmb)
class DirectorAgent:
    TOOLS = [...7 个 OpenAI function schema...]
    def __init__(self, ctx, llm_call=None, max_rounds=5)
    def build_system_prompt(self, project_id, focus_shot_index=None) -> str  # 实时快照
    def run(self, project_id, user_text, focus_shot_index=None,
            auto_render_single=False, emit=lambda ev, data: None) -> dict
    def execute_pending_action(self, project_id, action) -> dict
```
- **护栏判定顺序**，满足任意一条即放行：
  1. `confirmed`；
  2. `auto_render_single` 且不需要唤醒；
  3. 只重拍 1 镜、显卡在线、原话命中 `RESHOOT_RE`；
  4. 原话命中 `DIRECT_RE`，此时即使需要唤醒也放行。
- 以下情况不放行，返回 `pending_action`（规格书里的 JSON 结构，镜号从 1 开始计）：
  - 镜头数 ≥2；
  - 目标是云端，但 `power_state=="off"`；
  - 只有 1 镜，但不满足上面任何一条豁免。
- **快捷返工兜底**：`auto_render_single=True` 时，如果 LLM 本轮没有调用 `render_shots`，循环结束后服务端自动补调 `render_shots([focus])`。
- **需要唤醒云端时**：任务先**延迟入队**，状态是 queued，但先不放进 `job_queue`。后台线程执行 `ensure_autodl_online()`，成功后再 `job_queue.put`；失败就把任务标为 failed 并写入原因。这样前端立刻能拿到 `job_id` 开始轮询。
- 每轮的 tool 调用都 `emit("tool_start"|"tool_done"|"pending_action"|"assistant_message")`。用户消息、工具摘要（`tool_summary`）和助手回复都写进 `agent_messages`，确认卡数据存在 `meta_json.pending_action`。

#### [MODIFY] server.py（Phase 4 部分）
- `AgentContext`：
  - 项目读写：`get_project`、`save_project`、`patch_shot`；
  - 资产：`list_actors`、`list_sfx`、`mix_sfx`；
  - 渲染与合成：`render_shots`，复用 `new_video_job`，并按 refs 和 caps 选择 `local_r2v` 或 `local`；`compose`，从项目镜头组装参数后调用 `new_compose_job`，逻辑对齐前端 `handleCompose`；
  - GPU：`gpu_status`、`gpu_control`；
  - LLM：`generate_storyboard`、`compile_shots`。
- `GET/DELETE /api/agent/messages?project_id=`。
- `POST /api/agent/chat`：SSE 响应（`Content-Type: text/event-stream`、`Cache-Control: no-cache`、`Connection: close`），每个事件写入后 `flush`，结束时设置 `close_connection = True`。
- `POST /api/agent/confirm-action`：执行确认卡里的动作，返回 `{job_id, shot_uids}`，并把该卡标记为 confirmed。
- `new_video_job` 增加可选参数 `defer_enqueue=False`，不影响现有调用方。

#### [NEW] frontend/src/components/DirectorSidebar.jsx；[NEW] frontend/src/components/QuickReworkBar.jsx
- **侧边栏**：桌面端固定在右侧，宽 380px，可以收成边缘悬浮按钮；小于 `lg` 的屏幕变成抽屉。
  - 头部：`🎬 导演助手 Agent` 和清空按钮；
  - 消息流：用户气泡、工具胶囊（`✅ 已修改 #05 镜 (5s→6s)` / `🔔 已混入「…」音效`）、**确认卡**（镜号、目标显卡、预估耗时与 ¥、`[🎬 确认开拍]`）、灵感气泡；回车发送。
  - SSE 用 `fetch` + `ReadableStream` 解析，因为 EventSource 不支持 POST。
- **快捷返工条**：放在 StepOne 卡片和 StepTwo ShotCard 底部。输入框占位文字为 `✨ 对本镜提修改意见（例：台词没说完加到6秒 / 让他拍桌子 / 叠清脆铃声）`，配 `[仅改本镜]` 和 `[改戏并重拍]` 两个按钮。点击后自动展开侧边栏，把消息交给 Agent，并带上 `focus_shot_index`（重拍时再带 `auto_render_single`）。
- **App 联动**：
  - 收到 `project_updated` 时取消待执行的自动保存，然后 `openProjectById(pid, activeStep, {updateHistory:false, skipComposeRestore:true})` 热刷新；
  - 收到 `job_id + shot_uids` 时调用 `resumeBatchPolling(job_id, uids, 'video')`；
  - 收到 `compose_id` 时复用 compose 轮询（从 `handleCompose` 里抽出 `pollComposeJob(cid)`）。
- 工作台布局：`activeView==='studio'` 时主区域加 `lg:pr-[396px]`，侧边栏收起后去掉这个右边距。

#### [MODIFY] .env.example
按规格书第 5 节追加 `AGENT_*`、`LOCAL_COMFYUI_URL`、`AUTODL_*`。

---

## Verification Plan

### Automated Tests
每个阶段结束都跑：
```bash
python3 -m py_compile server.py core/*.py
npm --prefix frontend run build
python3 tests/smoke_v2.py            # 在临时目录用随机端口启动 server（--db 和输出目录都隔离），跑完自动关闭
```
`tests/smoke_v2.py` 只用标准库，按阶段逐步追加用例：
1. **P1**：启动后 `actors`/`sfx_assets` 两张表已建，`sfx_brass_bell` 已入库；`GET /api/sfx` 返回 2 条；`/studio-assets/sfx/brass_bell.wav` 返回 200。
2. **P1**：用 ffmpeg lavfi 生成测试 MP4（testsrc + 两段正弦夹静音），依次调用 stage-media（raw 和 multipart 各一次）、extract-from-media。断言 jpg 存在，wav 采样率 24000 且单声道；`/studio-assets/actors/<f>` 返回 200。另外造一个 `web/dist/assets/x.js` 并请求 `/assets/x.js`，确认返回内容是 JS 而不是演员文件。
3. **P1**：建一个项目，镜头指向测试 MP4，调用 mix-sfx 两次。断言 `__raw.mp4` 存在，且两次输出的峰值和 RMS 相差 <1dB，没有叠加翻倍。
4. **P2**：`parse_ssh_command("ssh -p 28670 root@connect.nmb1.seetacloud.com")` 解析正确。GpuManager 设 `idle_timeout_sec=2`、`tick_sec=0.2`，用 mock runner 模拟 manual_ssh 在线状态，约 3 秒内断言已调用 shutdown 命令，`active_target=="local"`，URL 已切回 `local_comfyui_url`，`lastEvent` 已写入。另外测 Pro 模式：用 mock http 走一遍 `power_on` → `list` running → `power_off`。
5. **P3**：`prompt_rules` 单测，覆盖 crepe 替换、Audio 净化、14 词 → 6s。历史项目（没有 `sceneZh` 字段）走 `GET /api/projects/<id>` 不报错；用注入的假 LLM 测 compile-shots。另外运行 `node tests/dialogue_roundtrip.mjs`，断言 `[Character 3] -> [Character 4]: What is it Tio?` 解析再序列化后完全一致。
6. **P4**：`evaluate_render_guard` 和 `DirectorAgent` 单测（假 ctx + 假 LLM）：
   - 单镜重拍且显卡在线：直接返回 `job_id`；
   - 6 镜全片渲染：返回 `pending_action`，渲染入队计数为 0；
   - 需要唤醒已关机的云端：返回 `pending_action`，且 `need_wake_cloud=true`；
   - 带「直接开拍」：放行；
   - `auto_render_single` 但 LLM 没调用 render：兜底补调；
   - `/api/agent/chat` 走真实 HTTP，LLM 换成假实现（通过环境变量 `AGENT_FAKE_LLM` 加载测试桩，**只在测试时生效**），验证 SSE 事件顺序，以及消息已经落库。

### Manual Verification（验收时由你操作）
- `npm --prefix frontend run dev` + `python3 server.py`：
  - 打开 🎭 资产库，拖入一段 MP4，截帧、提取原声、保存演员，然后在 Step 1 一键选角；
  - 顶栏 GPU 浮层：粘贴真实 AutoDL SSH 指令切换到云端，验证倒计时、+15 分钟、立即关机；
  - 改一镜中文画面，确认出现「待重编译」徽标，然后点生成视频，确认会先自动编译；
  - 侧边栏发「把第 5 镜加到 6 秒，让他拍一下桌子」，再在单镜返工条里点「改戏并重拍」，最后发「全片重拍」，确认弹出确认卡。
- 有真实 DeepSeek Key 时，人工评估 `scene_zh` 和编译后英文提示词的质量。
