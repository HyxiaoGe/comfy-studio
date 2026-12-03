# 短剧生产能力补齐：实施方案

> 状态：待实施（2026-12 起草）
> 范围：抽卡与版本管理、短剧默认值与按集组织（含场景库）、成片后期与 AI 标识
> 前置：本文依赖 2026-12 已完成的工程改造——提示词库与规则包（`prompts/`）、分镜级局部更新（`PATCH /api/projects/<id>`）、单镜失败隔离与按显卡排队、`server.py` 与前端拆分、E2E 测试。没有这些基础，下面的改动会互相踩数据。

---

## 0. 总览

### 0.1 为什么要做

Comfy Studio 现在能把一集样片从创意做到成片，但它是围绕《胡同煎饼》一集样片长出来的工具，离"批量生产短剧"还差三块：

| 缺口 | 现状 | 影响 |
|---|---|---|
| 抽卡与版本 | 每镜只保留一个视频，重拍直接覆盖 | AI 视频一次出片的可用率不高，生产的核心动作是"一镜出几条、挑最好的"，现在做不到，也回不去 |
| 按集组织 | 只有"项目"一层，默认 16:9、旁白模式 | 短剧动辄几十集，人物、画风、规则要跨集继承，竖屏中文对白才是主流形态 |
| 成片后期与标识 | BGM 固定压低、没有响度标准化、文件里没有任何 AI 标识 | 每集响度忽高忽低；不满足《人工智能生成合成内容标识办法》的显式 / 隐式标识要求，不能直接商用分发 |

### 0.2 建议顺序与工作量

| 阶段 | 内容 | 粗估工作量 | 说明 |
|---|---|---|---|
| A | 抽卡与版本管理（第 1 章） | 5~7 人日 | 对日常出片效率提升最直接 |
| B1 | 短剧默认值（第 2.2 节） | 1~2 人日 | 改动小，可以和 A 并行 |
| B2 | 剧集与分集（第 2.3 节） | 6~8 人日 | 依赖 B1 |
| B3 | 场景库（第 2.4 节） | 4~5 人日 | 依赖 B2 的剧集层；图像级一致性需要先做实验 |
| C | 成片后期与 AI 标识（第 3 章） | 3~4 人日 | 准备商用时必须先做 AI 标识（3.4 节），可以提到最前 |

工作量按"熟悉本仓库的一名工程师"估算，不含真实显卡上的效果调参时间。

### 0.3 通用约定

- **数据迁移**：所有表结构变更都在 `core/storage.py` 的 `_init_schema()` 里幂等执行（`PRAGMA table_info` 判断后 `ALTER TABLE`），与现有 `rule_packs_json`、`failed_json` 迁移写法一致。部署前备份 `outputs/studio.db`（用 SQLite backup API，见 `README`）。
- **写项目**：任何服务端代码修改分镜，都用 `apply_project_changes` / `patch_project_shot` 只写自己的字段，不要整份 `upsert_project`。
- **提示词**：新增的大模型提示词一律写进 `prompts/base/*.toml`，剧集专用的写成规则包。
- **测试**：每个阶段至少包含存储层单测、冒烟测试（`tests/smoke_v2.py` + `FakeComfy`）和一条 E2E（`tests/e2e/`）。涉及提示词的改动要更新快照并逐个检查 diff。
- **兼容**：已有项目在每个阶段上线后都必须能照常打开、出片、合成，不需要手工迁移。

---

## 1. 抽卡与版本管理

### 1.1 背景

**生产上的问题**：MiniMax H3 / 万相这类视频模型一次生成的结果不稳定，口型、手部、表情经常要重来。实际生产中，一镜往往要出 2~4 条再挑；挑完之后还会出现"新的这条不如上一条"的情况。

**代码现状**：

- 一镜只有一组视频字段：`videoFilename / videoDuration / videoHasAudio / videoSeed / videoMode / videoVer`（`frontend/src/data/projectSync.js` 的 `toPayloadShot`）。
- 每次出片都由 `studio/runner.py` 的 `_finish_video_shot` 调用 `patch_project_shot` 覆盖这组字段，同时把 `sfxMix` 清空。`videoVer` 只是给浏览器做缓存刷新的计数，不是版本记录。
- 旧视频文件仍留在 `outputs/videos/<job_id>_vNN.mp4`，但项目里已经没有任何引用，界面上找不回来，也没有清理机制。
- 一个任务里每镜只出一条，种子是 `job.seed + 镜头序号`（`runner._clip`）。重拍时 `studio/agent.py` 会用 `base_seed + time.time()` 换种子。
- 生图（`filename / imgVer / seed`）的情况相同。

### 1.2 目标与非目标

**目标**
1. 每次出片都保留为一个"版本（take）"，可以回看、对比、选用、删除。
2. 单镜或批量生成时可以一次抽 N 条（1~4）。
3. 选中哪条，成片合成、导演 Agent、字幕预览就用哪条，其他功能不需要感知"多版本"。
4. 混音（`sfxMix`）跟着版本走，切换版本不会把混音搞乱。
5. 磁盘可控：可以一键清理"未选用且超过 N 天"的版本文件。

**非目标（本期不做）**
- 自动评分和挑选（比如用视觉模型给口型打分）。数据结构里预留 `rating` 字段，留到以后。
- 跨镜头的版本组合（比如"整集回退到昨天的版本"）。

### 1.3 数据模型

**新表 `shot_takes`**

版本记录单独建表，不放进 `shots_json`。原因有三：版本会越积越多，放在分镜里会让每次 `PATCH` 的差异计算和传输都变大；清理时需要按时间和状态查询；Agent 的上下文快照不需要看到全部历史版本。

```sql
CREATE TABLE IF NOT EXISTS shot_takes (
    id TEXT PRIMARY KEY,              -- take_<hex>
    project_id TEXT NOT NULL,
    shot_uid TEXT NOT NULL,
    kind TEXT NOT NULL,               -- 'video' | 'image'
    status TEXT NOT NULL,             -- 'ready' | 'failed'
    filename TEXT NOT NULL DEFAULT '',
    seed INTEGER,
    job_id TEXT NOT NULL DEFAULT '',
    attempt INTEGER NOT NULL DEFAULT 0,   -- 同一任务同一镜的第几条（抽卡序号）
    meta_json TEXT NOT NULL DEFAULT '{}', -- duration / has_audio / mode / provider / width / height / error /
                                          -- prompt_digest（送进 ComfyUI 的最终提示词的 sha1）/ source（中文画面、对白快照）/
                                          -- sfx_mix（作用在本版本上的混音参数）
    rating INTEGER,                   -- 预留：人工或自动评分
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_takes_shot ON shot_takes(project_id, shot_uid, kind, created_at);
```

**分镜上新增两个字段**（写在 `shots_json` 里）：`videoTakeId`、`imageTakeId`，指向当前选用的版本。

**保留现有字段作为"当前版本的快照"**：`videoFilename` 等字段继续存在，值始终等于当前选用版本的值。这样 `ffmpeg_composer`、导演 Agent、字幕预览、前端卡片的现有逻辑都不用改。"选用某个版本"在实现上就是把该版本的字段写回这组快照字段，外加 `videoTakeId`。

### 1.4 后端改动

**`core/storage.py`**
- 建表与迁移：启动时为已有分镜补版本记录。凡是 `videoFilename` 非空、且没有 `videoTakeId` 的分镜，各生成一条 `status='ready'` 的版本，并回填 `videoTakeId`；图片同理。迁移必须幂等。
- 新增方法：`add_take(...)`、`list_takes(pid, uid, kind)`、`get_take(id)`、`delete_take(id)`、`set_take_note/rating(...)`、`list_prunable_takes(older_than, keep_selected=True)`。
- `select_take(pid, uid, take_id)`：在同一把锁里读版本、校验它属于该分镜，再用 `apply_project_changes` 写回快照字段和 `videoTakeId`，同时恢复该版本自己的 `sfxMix`。

**`studio/runner.py`**
- `_finish_video_shot` / `_finish_image_shot`：先 `add_take`，再决定要不要设为当前版本（规则见下），最后才计入任务进度。这和现在"先写项目、最后计入任务"的顺序一致，失败时不会重复计数。
- `_fail_shot`：写一条 `status='failed'` 的版本，记录错误信息。界面上可以看到失败过几次，但失败版本不能被选用。
- **自动选用规则**（建议默认）：分镜当前没有可用版本，或者本次任务带 `auto_select=true`（单镜"重拍"默认带），就把新版本设为当前；批量抽多条时，只有每镜第一条成功的版本自动选用，其余作为候选。是否改成"总是选最新"，见 1.9 节待决问题。
- **抽卡**：`new_video_job` 增加参数 `takes`（1~4）。任务内部把每个镜头展开成 `takes` 个渲染单元，单元结构加上 `attempt` 字段。
  - 种子：`seed = hash(project_id, shot_uid, job_id, attempt) % 2^31`。相同的重试请求能复现，同一镜的不同条之间种子一定不同。
  - 进度展示：`shot_states` 改为按"单元"计数。`public_job.items` 里带上 `index`（镜头序号）和 `attempt`。前端按 `(index, attempt)` 对应结果，沿用 B 阶段"按 index 而不是按数组位置对应"的做法。
  - 显卡排队不变：一个任务仍然持有一个 `endpoint_lock`，所有单元一次性提交给 ComfyUI（流水线）。
- **混音**：`studio/assets.py` 的 `mix_shot_sfx` 改为作用在当前版本的文件上，`__raw` 备份按版本文件名生成（`raw_backup_path` 已经是按文件名生成的，不用改），混音参数写进 `shot_takes.meta_json.sfx_mix`，同时写回分镜快照字段 `sfxMix`。

**新接口（新建 `studio/routes/takes.py`，并在 `studio/handler.py` 里组合进 `Handler`）**

| 方法与路径 | 作用 |
|---|---|
| `GET /api/takes?project_id=&shot_uid=&kind=video` | 列出该镜的版本（新的在前），包括当前选用的 id |
| `POST /api/takes/<tid>/select` | 选用某个版本（版本记录里有 project_id 和 shot_uid），返回更新后的分镜 |
| `PATCH /api/takes/<tid>` | 修改备注 / 评分 |
| `DELETE /api/takes/<tid>` | 删除版本：删记录，同时把文件移到 `outputs/trash/`。当前选用的版本不允许删 |
| `POST /api/takes/prune` | 清理：`{older_than_days: 7, dry_run: true}`，返回将要删除的文件与大小，`dry_run=false` 时执行 |
| `POST /api/generate-video` | 增加 `takes` 参数；单镜重拍增加 `auto_select` 参数 |

版本接口不挂在 `/api/projects/<pid>/...` 下：`studio/http_base.py` 的路由只支持"精确路径"和"前缀 + 剩余部分"，`/api/projects/` 这个前缀已经被项目的 GET / PATCH / DELETE 占用，嵌套路径会被它们吃掉。所以统一用 `/api/takes` 加查询参数。

**导演 Agent（`core/director_agent.py`）**
- `render_shots` 工具增加可选参数 `takes`。计算确认卡的预估耗时和费用时乘以条数（`gpu_estimate(n * takes, ...)`）。`takes > 1` 一律弹确认卡，除非用户原话写明了"直接"。
- 新工具 `select_take(shot_index, which)`：`which` 取 `"previous"` / `"latest"` / 版本序号，支持"第 3 镜换回上一条"这类审片意见。
- 系统提示词里每镜只增加"共 N 个版本，当前第 k 个"一行，不列出全部历史。

### 1.5 前端改动

- **`components/shot/` 新增 `TakeStrip.jsx`**：放在详情卡媒体区下方，每个版本一个小缩略图，标注序号、种子、时间和失败标记，当前版本高亮。点击切换预览，按钮"选用此条"。缩略图第一版直接用 `<video preload="metadata">` 的首帧；性能不够时，再加服务端截帧接口（可复用 `core/asset_library.extract_still_frame`）。
- **`TakeCompareModal.jsx`**：并排对比 2~4 条，同步播放和暂停，可以单独静音，底部按钮"选用"。
- **新 hook `useShotTakes(projectId, uid)`**：负责拉取和缓存版本列表，在任务轮询拿到该镜的新结果时刷新。
- **生成入口**：第二步批量按钮旁加"每镜抽 N 条"选择（1/2/3/4，默认 1）；单镜按钮加下拉菜单"抽 2 条 / 抽 4 条"。云端 4090 和百炼计费场景下，按钮文案显示预估费用。
- **`useJobPolling`**：结果按 `(index, attempt)` 对应。只有当新版本被服务端设为当前时，才更新卡片上的快照字段；其余版本只刷新 `TakeStrip`。
- **网格视图（`ShotGridCard`）**：只显示当前版本，角标显示版本数。

### 1.6 迁移与兼容

- 启动迁移给已有视频和图片各补一条版本记录（见 1.4 节），老项目打开后每镜都显示"1 个版本"。
- 磁盘上没有被引用的历史文件（`<job>_vNN.mp4`）可以选择性导入：提供一次性管理命令，按 `jobs` 表的 `items_json` 里的 `uid` 和 `index` 找回所属分镜，再补成版本记录。默认不执行，避免误挂载。
- `toPayloadShot` 增加 `videoTakeId / imageTakeId`。旧版前端不认识这两个字段，但因为自动保存只提交差异，不会把它们冲掉。

### 1.7 测试与验收

| 层 | 用例 |
|---|---|
| 存储单测 | 迁移幂等；`select_take` 写回快照字段与 `sfxMix`；不能删除当前版本；`prune` 的 `dry_run` 不删文件 |
| 冒烟 | `FakeComfy` 下单镜抽 3 条 → 3 条版本、种子互不相同、第 1 条自动选用；让第 2 条失败 → 1 条失败版本，任务仍是 `done`；选用第 3 条 → 项目快照字段变化，合成任务拿到的是第 3 条的文件 |
| Agent 单测 | `render_shots(takes=3)` 返回的确认卡里费用是 3 倍；`select_take("previous")` 正确回退 |
| E2E | 第二步抽 2 条 → 版本条出现 2 个缩略图 → 选用第 2 条 → 刷新页面后仍是第 2 条 → 合成接口收到第 2 条的文件名 |

**验收标准**：老项目零操作可用；重拍不再丢失旧结果；在 4090 上抽 4 条时，总耗时接近单条耗时 × 4，流水线提交不退化。

### 1.8 风险

- **磁盘**：竖屏 768p、5 秒的视频每条约 2~5MB，按每镜 4 条、每集 60 镜、100 集估算，可达几十 GB。需要清理功能，dev 服务器上也要做磁盘监控。
- **成本**：抽卡会成倍增加云端费用。确认卡、按钮上的费用提示和默认 1 条，这三层要一起做。

### 1.9 待决问题

1. 单镜"重拍"之后，新结果是否总是自动设为当前？建议是。批量抽卡时只自动选每镜第一条成功的。
2. 删除的版本是进 `outputs/trash/` 保留 7 天，还是直接删除？
3. 是否需要"整集锁定"，即锁定后不再自动替换任何镜头的当前版本？

---

## 2. 短剧默认值与按集组织

### 2.1 背景

**业务形态**：国内 AI 短剧的主流是竖屏 9:16、中文对白、每集 1~3 分钟、几十集起步。每集开头要有钩子，结尾要留悬念或付费卡点。人物、画风、场景都要跨集保持一致。

**代码现状**：

- 新项目默认 16:9：`useStudioState` 里 `aspectValue` 默认 `'1344x768'`，`ASPECT_RATIOS` 第一项也是 16:9。9:16（`768x1344`）可以选，但不是默认。
- 默认旁白模式：`dialogueMode` 默认 `'narration'`；从首页生成分镜时，`useStoryboard` 里写死了 `source === 'home' ? 'narration'`。项目是旁白模式但镜头里有台词时，服务端编译按英文对白兜底：`studio/agent.py` 的 `render_shots` 写死 `dialogue_en`，`studio/routes/jobs.py` 在请求没带对白模式时，只有镜头标了中文才用 `dialogue_zh`，否则也按英文。
- 分镜提示词按绘本结构写：`prompts/base/llm.toml` 里是"全景定场 → 中景推进 → 近景高潮 → 温暖收尾"。单次最多 30 镜、300 秒（`core/llm_client.py`）。
- 只有"项目"一层（`projects` 表），没有剧集、分集的概念。跨集一致性只能靠每集手工从演员库选角、手工复制画风前缀。
- 规则包现在是项目级的（`projects.rule_packs_json`），天然适合上移到剧集级。
- 资产库只有演员和音效，没有场景。H3 Ref2VA 最多 5 张参考图（`runner._prepare_comfy_video` 里的 `ref_paths[:5]`），目前全部给了角色。
- 字幕样式按画面高度计算（`ffmpeg_composer._write_ass_subtitles`：字号取 `height × 0.064`，上限 72；底边距取 `height × 0.07`）。竖屏下没有考虑平台界面对底部的遮挡。

### 2.2 短剧默认值（B1）

**改动**
1. **新项目默认值**做成可配置项：存在 `studio_settings` 的 `project_defaults` 键里，值为 JSON，默认 `{"aspect": "768x1344", "dialogue_mode": "dialogue_zh", "mode": "video"}`，可在设置面板修改。
   - 前端：`useStudioState` 的初始值、`useNavigation.createBlankProject`、`useStoryboard` 的首页分支都改为读这份默认值，去掉写死的 `'narration'`。
   - 后端：`upsert_project` 新建项目时，字段缺省值取自这份默认值。注意 `storage.normalize_project_field` 现在把 1344/768 写死成兜底值，需要改成"新建时读默认值、更新时保留原值"。
   - 服务端编译兜底不再写死 `dialogue_en`：旁白模式下有台词时，按项目默认的对白语言（中文）编译。
2. **分镜结构**：在 `llm.toml` 中把第 3 条"镜头景别要有起承转合（……温暖收尾）"改成模板变量 `{{structure_rule}}`，按项目的"叙事结构"取值：
   - `picture_book`（绘本，现有行为）：保留原文，用快照测试保证逐字不变。
   - `short_drama`：开头 3 秒内给出冲突或悬念钩子；每 15~20 秒一个情绪转折；结尾停在悬念或反转上，不要温暖收尾。
   新项目默认 `short_drama`，已有项目按 `picture_book` 处理（与规则包的迁移思路一致）。
3. **竖屏字幕安全区**：竖屏时底边距提高到画面高度的 15%~20%，避开平台的点赞、评论等按钮区域。具体数值用 1~2 个目标平台的截图实测后定，写成可配置项。字号上限按竖屏宽度重新核算，避免一行只放得下几个字。
4. **H3 画布**：`video_runner._resolve_h3_native_canvas(768, 1344)` 已经得到 768×1344，不用改。3060 本地出片走 `h3_megapixels=0.4`，竖屏下画质要单独确认，必要时 3060 只做预览、4090 出终片。

**测试**：快照测试新增 `short_drama` 结构的分镜提示词；E2E 新建项目后断言默认是 9:16 和中文对白；合成冒烟测试在竖屏下断言 ASS 字幕的 `MarginV` 符合配置。

### 2.3 剧集与分集（B2）

**数据模型**

```sql
CREATE TABLE IF NOT EXISTS series (
    id TEXT PRIMARY KEY,               -- series_<hex>
    title TEXT NOT NULL,
    logline TEXT NOT NULL DEFAULT '',  -- 一句话梗概
    bible_json TEXT NOT NULL DEFAULT '{}',
        -- 剧集设定：世界观、主线、人物小传（与演员库 actor_id 关联）、禁忌（不能出现的内容）、口吻风格
    cast_json TEXT NOT NULL DEFAULT '[]',
        -- 剧集角色表：[{actor_id, role_name, slot_hint}]，分集默认继承
    prefix TEXT NOT NULL DEFAULT '',   -- 剧集统一画风前缀
    rule_packs_json TEXT NOT NULL DEFAULT '[]',
    defaults_json TEXT NOT NULL DEFAULT '{}',   -- 画幅、对白模式、叙事结构、每集目标时长
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
```

`projects` 表新增列：`series_id TEXT DEFAULT ''`、`episode_no INTEGER DEFAULT 0`、`episode_outline TEXT DEFAULT ''`、`episode_summary TEXT DEFAULT ''`。

一个项目就是一集。`series_id=''` 的项目是"独立项目"，也就是今天所有项目的状态，行为完全不变。

**继承规则**（在服务端统一实现成 `effective_project(pid)`，所有读取"生效配置"的地方都走它）
- 规则包：剧集规则包 + 分集自己的规则包，按顺序去重合并。`studio/compiler.project_rule_packs` 改为读这份合并结果。
- 画风前缀：分集为空时用剧集的。
- 角色：分集 `ref_images` 为空时，按剧集 `cast_json` 从演员库生成；分集可以覆盖（比如本集客串角色）。
- 默认值：剧集 `defaults_json` 优先于全局 `project_defaults`。

**接口**

| 方法与路径 | 作用 |
|---|---|
| `GET/POST /api/series`、`GET/PATCH/DELETE /api/series/<id>` | 剧集增删改查。删除剧集不删分集，分集变回独立项目 |
| `GET /api/series/<id>/episodes` | 分集列表与状态（分镜数、已出视频数、是否已合成） |
| `POST /api/series/<id>/outline` | 大模型生成 N 集大纲（每集：标题、梗概、开头钩子、结尾卡点），只返回结果，不落库 |
| `POST /api/series/<id>/episodes` | 按大纲新建一集或多集（项目），自动带上 `episode_no` 与 `episode_outline` |
| `POST /api/projects/<id>/summary` | 生成并保存本集剧情摘要，供下一集生成分镜时引用 |

**提示词**（`prompts/base/llm.toml` 新增）
- `[llm.series_outline]`：输入剧集设定和总集数，输出每集大纲。要求每集有钩子和卡点，并且与前后集衔接。
- `[llm.episode_summary]`：把一集的分镜和台词压缩成 150~300 字摘要。
- `[llm.storyboard]` 增加可选段落 `{{series_context}}`：剧集设定精简版 + 本集大纲 + 前 1~2 集摘要。只放摘要、不放全文，控制 token 消耗。没有剧集的项目这一段为空，按 `prompt_lib.render` 的规则整行删除，独立项目的快照因此保持不变。

**前端**
- **首页**：增加"剧集"列表，与现有"最近项目"并列。新建时可以选择"新建剧集"或"新建独立项目"。
- **剧集页**（新路由 `/series/<id>`）：设定编辑（世界观、主线、人物小传）、角色表（从演员库挑选并命名）、统一画风与规则包、分集列表（每集一行，显示状态，"生成后续 N 集大纲"、"进入第 N 集"）。
- **工作台**：顶栏显示"剧名 › 第 N 集"，可以返回剧集页；第一步的选角区显示"继承自剧集"标记，可一键恢复成剧集角色。
- 代码位置：新增 `hooks/useSeries.js`、`components/series/*`。`lib/appRoute.js` 增加 `/series/<id>` 路由解析。

**导演 Agent**：系统提示词增加"剧集：《X》第 N 集，本集大纲：……"两行。新工具 `generate_next_episode_outline` 可以放到后续再做。

**迁移**：只加列、建新表，现有项目 `series_id=''`，不受影响。

**测试**：存储单测覆盖继承规则；冒烟测试用假大模型生成 3 集大纲，按大纲建 3 集，断言规则包、画风和角色都已继承；E2E 走一遍新建剧集 → 生成大纲 → 进入第 2 集 → 选角区显示继承标记。

### 2.4 场景库（B3）

**背景**：角色有参考图锁脸，但背景（同一个客厅、同一间办公室）每镜都会漂移。现在只能靠在每镜英文提示词里重复写背景描述，而且这些描述由大模型每镜单独生成，措辞每次都不一样。

**分两步做**

1. **文本级一致（先做）**
   - 新表 `scenes`：`id, series_id(可空), name, description_zh, prompt_en, image_filename, tags_json, created_at, updated_at`。
   - 分镜新增字段 `sceneId`。编译器（`compile_shots_prompts`）和分镜生成在拼提示词时，把场景的 `prompt_en` 作为固定背景描述注入，并要求模型不要另写背景。`video_runner.build_video_prompt` 也在 `[Shot 1]` 段落里拼入这段固定描述，保证即使用户手改了英文提示词，背景描述也一致。
   - 第一步每镜增加"场景"下拉框；剧集页增加场景管理（可以从某一镜的画面截帧作为场景参考图）。
2. **图像级一致（先做实验再决定）**
   - 方案 a：首帧图生视频（I2V）。场景参考图配合 Kontext 生成首帧，再走 H3 Base 的 I2V。代价是失去 Ref2VA 的多角色锁脸和原声。
   - 方案 b：把场景图作为 Ref2VA 的一张参考图，占用 5 个槽位之一，在 `subject_definitions` 中声明它是环境参考而不是人物。需要先在 4090 上实测 H3 是否支持"非人物参考图"的语义，以及会不会把场景图里的元素当成角色。
   - 在实验结论出来之前，不改 `build_ref2v_workflow` 的参考图逻辑。

**测试**：快照测试新增"带场景"的 H3 提示词用例；E2E 覆盖给两镜选同一场景后，编译出的英文提示词都包含同一段背景描述。

### 2.5 待决问题

1. 新项目默认值是全局统一，还是允许每个剧集各自设置？建议两者都支持：剧集优先，全局兜底。
2. 每集目标时长默认多少？这会影响分镜数和每镜秒数（`plan_storyboard_scope`），建议 90 秒。
3. 剧集之间能否共用演员？建议可以，演员库仍是全局的，剧集只保存引用。
4. 场景图像级一致选方案 a 还是 b，需要先做实验。

---

## 3. 成片后期与 AI 标识

### 3.1 背景

**音频现状**（`core/ffmpeg_composer.py`）
- 最终混音用 `amix=...:normalize=0` 把 TTS、视频原声、BGM 叠在一起，**没有任何响度标准化**。不同镜头 H3 原声的响度本来就不一样，所以每集成片响度忽高忽低，和平台上其他视频放在一起也会偏响或偏轻。
- BGM 的"闪避"是一个固定系数：只要有人声，BGM 整首乘以 0.42（`eff_vol = raw_vol * 0.42`），没有人声的段落也一样被压低。这不是真正的闪避。
- 单镜叠音效（`core/asset_library.mix_sfx_into_video`）只用了 `alimiter`，问题不大。
- 编码：`libx264 -crf 20` 或 `h264_nvenc -cq 20`，AAC 192k，`-movflags +faststart`，**不写任何元数据**。

**合规背景**
- 国家网信办、工信部、公安部、广电总局于 2025 年 3 月 14 日联合发布《人工智能生成合成内容标识办法》，配套强制性国家标准《网络安全技术 人工智能生成合成内容标识方法》（GB 45438-2025），两者均自 2025 年 9 月 1 日起施行（[来源](https://www.lexology.com/library/detail.aspx?g=b427f897-efdd-481d-90ca-a8fabf57ba87)）。
- 办法要求对 AI 生成合成内容同时做**显式标识**（用户能直接看到或听到的提示）和**隐式标识**（写在文件元数据里的信息）（[来源](https://xenospectrum.com/china-to-make-labels-and-metadata-signs-mandatory-for-all-ai-generated-content-from-september-2025/)）。
- 全国网络安全标准化技术委员会另行发布了配套的标准实践指南，其中包括"文件元数据隐式标识"的实现指引（[来源](https://note.com/kykip/n/n75176ce7afc1)）。
- 视频显式标识的具体位置、时长、文字，以及隐式标识的元数据字段名和写入位置，**以标准原文和实践指南为准**。本文只给出实现框架，实施前必须对照原文逐条核对。
- 各分发平台在上传时通常还要求创作者主动声明内容由 AI 生成，这一步在平台侧完成，不在本工具范围内。

（以上法规信息为转述，不是原文引用。）

### 3.2 响度标准化

- 在合成的最后一步，对最终混音做两遍 `loudnorm`（EBU R128）：
  - 第一遍只测量（`print_format=json`），拿到 `input_i / input_tp / input_lra / input_thresh`；
  - 第二遍带上这些测量值，并设 `linear=true` 做线性归一，避免动态压缩带来的"抽吸"感。
- 目标值做成配置项。默认建议积分响度 −14 LUFS、真峰值 −1.0 dBTP、LRA 11，这是流媒体常用的参考值。**投放前以目标平台的官方要求为准**，必要时按平台分档。
- **对白一致性**：在混音之前先对每镜的视频原声做一遍单独测量，把对白归一到同一个中间电平（例如 −20 LUFS），再进入混音。否则即使整片做了归一，镜头之间对白忽大忽小的问题依然存在。
- 实现位置：`ffmpeg_composer._concat_with_xfade` 的音频链路。测量用的 ffmpeg 调用封装成 `measure_loudness(path_or_filter)`，单独可测。
- 合成记录（`compositions` 表）新增 `loudness_json` 列，保存测量值与目标值，方便排查。

### 3.3 侧链闪避

- 用 `sidechaincompress` 替换固定的 0.42 系数：BGM 作为主输入，人声轨（TTS 与视频原声的合并）经 `asplit` 后一路作为侧链信号。只有在有人声的时段 BGM 才被压低，无人声时恢复原音量。
- 起步参数可以设为 `threshold=0.05:ratio=8:attack=20:release=400`，用 2~3 集样片试听后再定。
- 保留旧行为作为选项（`ducking_mode: "static" | "sidechain"`），旧项目默认 `static`，新项目默认 `sidechain`。这样已有成片重新合成时，听感不会突然变化。

### 3.4 AI 标识

**显式标识（画面）**
- 合成时用 `drawtext` 在画面上叠加标识文字（如"AI 生成"），字体复用 `_default_cjk_font()`。另一种做法是用 `overlay` 叠一张透明 PNG 标识图。
- 位置、字号、透明度、出现时段（全片常驻，或开头 N 秒）都做成配置项，默认值按 GB 45438-2025 对视频显式标识的要求设定。默认开启。关闭时界面要给出明确提示，合成记录里也要记下"未加显式标识"。
- 标识要和字幕、竖屏安全区（2.2 节）一起排版，互不遮挡。

**显式标识（声音）**：标准对音频内容另有提示要求。本工具的成片是"视频 + 音频"，先确认视频画面上的标识是否已经满足要求。如果还需要语音提示，再在片头加一段可配置的提示音频。

**隐式标识（元数据）**
- 合成输出时用 `-metadata` 写入标识信息，字段按标准附录与实践指南定义，大致包括：生成合成标签、服务提供者名称或编码、内容制作编号等。字段名和取值以原文为准。
- MP4 容器需要加 `-movflags use_metadata_tags`，才能写入自定义键。写完用 `ffprobe -show_format` 读回校验，写入失败时整个合成任务判为失败，不能静默跳过。
- 单镜视频（`/videos/` 下载）和单镜混音后的文件也同样写入元数据。只要文件可能被下载传播，就都要带上标识。
- 服务提供者名称或编码、内容制作编号的生成规则（建议用 `compose_id`）做成配置项，写入 `.env.example` 说明。

**界面**：第三步合成面板增加"AI 标识"区域（显式标识开关与预览、元数据开关），以及"响度目标"和"闪避方式"两个选项。合成完成后显示测得的响度，以及"已写入 AI 标识"的结果。

### 3.5 测试与验收

| 用例 | 断言方法 |
|---|---|
| 响度 | 合成后用 `ffmpeg -af ebur128` 测量，积分响度与目标值相差不超过 1 LU，真峰值不超过 −1 dBTP |
| 镜头间对白一致 | 构造两镜原声响度相差 10 dB 的测试视频，合成后分段测量，差值小于 2 dB |
| 侧链闪避 | 构造"前 2 秒有人声、后 2 秒无人声"的输入，用 `astats` 分段测 BGM 电平，前段明显低于后段 |
| 显式标识 | 抽取一帧，对比标识区域与无标识版本的像素差，确认标识存在且不与字幕区域重叠 |
| 隐式标识 | `ffprobe` 读回元数据，字段齐全且与配置一致；单镜下载的文件同样带有元数据 |
| 兼容 | 旧项目用 `static` 闪避重新合成，音频与改造前逐样本一致（关闭响度标准化时） |

这些用例都可以在 `tests/smoke_v2.py` 里用 lavfi 生成的测试音视频完成，不依赖显卡。

### 3.6 待决问题

1. 响度目标是否按投放平台分档？需要先确认目标平台的要求。
2. 显式标识用文字还是图标，全片常驻还是只在开头出现？以标准原文为准，同时兼顾观感。
3. 隐式标识里的"服务提供者编码"填什么？如果以个人身份发布，可能只需要平台侧的标识，需要确认。

---

## 4. 附：与本文相关但不在范围内的事项

- **鉴权**：服务监听 `0.0.0.0` 且没有鉴权，但能开关付费的 4090、调用计费接口。按此前约定暂缓，商用或开放访问前必须补上。
- **素材版权**：现有演员和音效来自《绝命毒师》，声音克隆的是真人演员。商用前需要替换成有授权的素材，或者改用原创角色和 AI 设计的音色。
- **自动挑版本**：1.2 节已预留 `rating` 字段，以后可以接入视觉或口型评估模型自动初筛。
