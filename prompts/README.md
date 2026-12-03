# 提示词库

所有发给模型的文本都在这里：视频提示词模板、改写规则、LLM 系统提示词、导演 Agent、定妆照。
Python 代码（`core/`）只负责拼装逻辑，比如角色槽位编号、对白轮次和视线朝向，不再写死句子。

```text
prompts/
├── base/                  所有项目共用
│   ├── rules.toml         改写规则、场景锚点、画面媒介推断、音效词表、台词时长
│   ├── video_h3.toml      MiniMax H3 Ref2VA / Base 模板
│   ├── video_bailian.toml 百炼万相模板
│   ├── image_kontext.toml FLUX Kontext 生图模板
│   ├── llm.toml           分镜生成、增量编译、旁白、配乐、H3 编译铁律、示例词
│   ├── agent.toml         导演 Agent 系统提示词
│   └── portrait.toml      定妆照画风
└── packs/                 规则包：只对启用它的项目生效
    └── hutong_jianbing.toml
```

## 什么时候写进 base，什么时候写成规则包

- 所有剧都成立的规则写进 `base/`，例如"有台词时用近中景""Audio 段不写人声"。
- 只有某部剧、某类场景才成立的规则写成规则包，例如煎饼摊站位、`crepe → jianbing`。
- 判断方法：如果把这条规则用到一部都市职场剧上会出错，它就不该进 `base/`。

## 规则包

项目的 `rule_packs` 字段决定启用哪些规则包，按数组顺序叠加在 `base/` 之上：

```bash
# 查看可用规则包
curl http://127.0.0.1:8899/api/prompt-packs
# 给项目启用规则包（POST /api/projects 时带上 rule_packs；不带则保留原值）
curl -X POST http://127.0.0.1:8899/api/projects -H 'Content-Type: application/json' \
     -d '{"id": "proj_xxx", "rule_packs": ["hutong_jianbing"]}'
```

- 新项目默认不启用任何规则包。
- 规则包机制上线前已存在的项目，会在数据库迁移时自动启用 `hutong_jianbing`，这些项目的提示词逐字不变。

规则包能做的事：

| 写法 | 效果 |
|---|---|
| `[examples]` 下同名键 | 替换 LLM 提示词里的示例词（如把通用示例换成本剧角色） |
| `[[rewrite]]` / `[[anchor]]` / `[[llm.iron_rules]]` 同 `id` | 整条替换 |
| 同上，新 `id` | 追加到末尾；加 `insert_before = "<id>"` 可插到指定条目前面 |
| 任意表的同名键 | 覆盖该键 |

## 模板语法

- `{{name}}` 或 `{{ex.name}}`。`ex` 指向 `[examples]`，任何模板都可以直接引用。
- 某一行只有一个占位符、并且值为空字符串时，整行删除。
- 多行字符串统一用 `'''...'''`（字面量，不处理反斜杠）。收尾的 `'''` 单独成行时产生的那一个结尾换行会被去掉；需要以换行结尾时，在末尾多留一个空行。
- 正则统一用单引号字面量 `'...'`，默认忽略大小写（`flags = "i"`）。

## 改写规则 `[[rewrite]]`

```toml
[[rewrite]]
id = "jianbing_outside_stall"
stage = "llm_output"                    # 生效阶段，见 rules.toml 顶部说明
warning = "已将……改写为……"              # 可选：文本被改动时提示用户
skip_if = [{ scene = '摊|夜市' }]       # 可选：任一条件满足就跳过整组
rules = [
  { pattern = '\bcrepes?\b', replace = "jianbing" },
  { pattern = '\bstalls?\b', replace = "table", only_if = { scene_empty = false } },
]
```

条件字段可以组合，组合时要求全部满足：`scene`、`text`、`text_not`（正则），以及 `scene_empty`（布尔）。
其中 `text` 是正在改写的英文，`scene` 是中文画面描述加字幕。

## 修改之后

```bash
.venv/bin/python -m unittest tests.test_prompt_lib tests.test_prompt_snapshots
```

- 快照测试不通过，说明输出变了。如果是有意修改，执行 `UPDATE_SNAPSHOTS=1 .venv/bin/python -m unittest tests.test_prompt_snapshots`，并在提交前逐个检查 `tests/snapshots/` 的 diff。
- `default_*` 快照代表新项目（不启用规则包），其余快照代表启用 `hutong_jianbing` 的旧项目。
- 服务进程会缓存提示词，改完 TOML 需要重启服务才生效。
