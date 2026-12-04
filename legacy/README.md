# Legacy V2 Archive (`v2-legacy-short-drama`)

本目录归档了 Comfy Studio V2（单集短剧分镜工作台原型）的后端与测试代码，完整历史快照已打 Git 标签 `v2-legacy-short-drama`。

## 归档内容
- `server.py` / `studio/`：原基于 `ThreadingHTTPServer` 的短剧 Web 服务层与进程内任务调度。
- `core/`：原 ComfyUI 调用、MiniMax H3 / 百炼视频拼装、导演 Agent（`director_agent.py`）、FFmpeg 合成器（`ffmpeg_composer.py`）、AutoDL 算力管理（`gpu_manager.py`）与 OSS 中转（`oss_relay.py`）。
- `presets/`：原演员模板与种子音效。
- `tests/`：原提示词快照与冒烟测试。

> 根目录下的 `workflows/` 与 `prompts/` 作为跨版本共享资产继续保留在仓库顶层。后续在 V3 平台底座上推进 `modules/short_drama` 模块迁回时，可直接参考或抽取本目录中的领域逻辑。
