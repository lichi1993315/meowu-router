# AI 调用监控台（/theater）

`https://api.meowuisland.com/theater`：看线上 AI 调用的输入 prompt、输出、版本、玩家、耗时和成本，并人工打标。打开默认是「成本」页（见文末 [成本总览](#成本总览tabcost)），审稿分三个区域：

| 区域 | 内容 | 存多少 |
| --- | --- | --- |
| 小剧场 | 双猫小剧场、今日汇报、猜词、演后印象，开发机的编剧 / 润色 / 导演 | 全部 |
| 玩家对话 | 和猫聊天（快速回复、接着的动作）、居民聊天、驿站领养 | 全部 |
| 后台生成 | 岛屿日记、情节记忆、认知反思、猫自己行动、其他带 `prompt_cache_key` 的调用 | 抽样 `AI_BACKGROUND_PERCENT`（默认 5%，按日志路径哈希取，重读时选中的不变） |

登录用 Bug 看板的账号（`.secrets/bug_admin.json`），会话 cookie 只在 `/theater` 下有效。

## 数据从哪来

- router 把每次 `/chat/completions` 写进 `output/<X-User-ID>/<时间>-<id>.jsonl`（一行 request、一行 response）。这些日志在工作机备份核对之后才删（见 [output-backup](output-backup.md)）。
- `theater-ingest` 服务每 60 秒扫一遍 `output/`，把上面三个区域的调用抄进 `data/theater_monitor.sqlite3`，所以监控台和打标不受日志清理影响。
  - 请求和响应 JSON 用 zlib 压缩后存，去掉 Gemini 的 thought signature 和空的 `vertex_ai_*` 字段，每条约 10 KB。
  - 2026-12-01 实测，一周约 55 MB。
  - 看过的文件按大小记在 `seen` 表，文件变大才重读。只有请求、10 分钟还没响应的，记成「没有收到响应」。
- `conversations.db` 的 `conversations` 表只抽了 `<user_query>` 和回复文本：小剧场、居民、驿站、日记的正文都不在里面。**2026-12-01 之前这些调用的正文都已经被日志清理删掉了，找不回。**
- 打标存在 `labels`（整条）、`line_labels`（小剧场单句）、`label_history`（每次改动），重新导入不会覆盖。

## 怎么认出各类调用

识别代码：小剧场在 `theater_store.classify`，其余在 `ai_kinds.classify`。

| 类别 | `prompt_cache_key` | 玩家原话在哪 | 玩家看到什么 |
| --- | --- | --- | --- |
| 双猫小剧场 / 今日汇报 / 猜词（Unity） | 含 `lumina-live:<sha>` / `lumina-recap:<sha>` / `lumina-guess:<sha>` | 话题：`# 这一场的话题` 下的「X」是玩家选的话题；素材：`# 必须用上的素材` 各行的「X」 | 工具参数里的台词 |
| 演后印象（Unity） | `pair-impression-v<n>` | — | — |
| 小剧场（Lumina 桌面版） | `meowu-island-theater:v<n>:<part>` | 同上 | 同上 |
| 开发机编剧 / 润色 / 导演 | 无，prompt 开头 60 字含「小剧场」 | `话题：「X」` | — |
| 猫 · 快速回复 | Unity `…:no-tools-v<n>`；桌面版 `meowu-island-cat-chat:v<n>` | `<user_query>名字: 话</user_query>`；桌面版 `# 玩家刚对你说的话` 下的「X」 | 回复正文（一句，少于 30 字） |
| 猫 · 接着的动作 | `…:resident-tools-v<n>…`，带玩家原话 | 同上；没有主人的猫在 `<current_mission>` 第一行 `名字: 话` | 工具里的 `self_talk`、`talk` 等 |
| 猫 · 自己行动（后台） | `…:resident-tools-v<n>…`，不带玩家原话 | — | — |
| 居民聊天 | `meowu-island-resident:v<n>:<open\|reply>` | reply 才有：`# 玩家刚刚对你说的话` 下的「X」 | `resident_chat` 的 `line`、`quickReplies`、`bond` |
| 驿站领养 | Unity `pawfishing-first-cat:v<n>:station_chat`；桌面版 `meowu-island-adopt:v<n>:chat` | Unity：最后一条 user 消息的 JSON `message`；桌面版：`# 玩家这次写的` | `station_chat.replies` 三只猫各一句 |
| 日记 / 情节记忆 / 反思 | `island-diary-*` / `episode-tools-*` / `reflection-tools-*` | — | — |

- 没有 `prompt_cache_key`、开头也不提小剧场的调用（开发机脚本）一律不收。
- 改了识别规则就把 `theater_store.CLASSIFIER` 加一：下一轮导入会把日志全部重读一遍，不再收的调用会删掉（有打标的保留）。
- 3 是加上玩家对话和后台生成的那一版。
- 同一句玩家话引出的「快速回复」和「接着的动作」按同一玩家、同一句话、2 分钟内互相关联。对话串取这次调用所在的一段对话（session）：同一玩家、同一次启动游戏（`X-Session-ID`），中间停了 15 分钟以上（`THEATER_SESSION_GAP_MINUTES`）再切开，所有猫和居民都算在内。
- 「玩家对话」左栏按玩家 → 一段段对话两级列出（`/theater/api/sessions`）：筛选决定哪些调用命中，命中任一调用的整段都列出，卡片上写命中几次 / 共几次。玩家可按最近、聊天次数、对话段数、每段长度（次数 ÷ 段数）排序。
- 「玩家对话」的统计页有「玩家聊了多少」：所选时间内每位玩家的聊天次数、对话段数、每段长度的合计 / 平均 / 中位数 / 最多，以及各项前 10 名（只算正式版）；点一位玩家跳到「调用」只看这位玩家的全部对话。
- 每句玩家话标出来源（`theater_store.chat_marks`）。客户端不上报来源，按原文对照 Unity 客户端的固定文案判断：对居民是选项 1 / 选项 2（上一句回复的 quickReplies）、点赞（「绝了！」等四句）、点踩后选项（「聊聊你最近在迷什么」「说说岛上的新鲜事」）、其余算打字；对猫是「你好」按钮、预设短句、其余算打字（玩家手打「你好」会算成按钮）。改了客户端文案要同步 `THUMBS` / `AFTER_DISLIKE` / `CAT_PRESETS`。
- 底部聊天栏（含 1–9 快捷短句）发的话不指定猫，附近最多两只猫各回一次。同一句话 2 分钟内被另一只猫回，算同一句（`echo`），对话串里并成一个气泡、标「N 只猫回了」，来源占比、句数和会话卡片都只算一次。
- 筛选里的「只看玩家说过话的」（`said=1`）只留玩家说了话的调用：居民开口没人接、猫自己动作、只有开场的对话段都不再列出。
- 居民主动开口按结局分两类：10 分钟内玩家对这位居民说了话、且中间这位居民没再开口，算「接上了」，否则「没接上」。开场白在玩家走近时就预取，只有选了「聊天」才显示，所以「没接上」里没看到和看到没回分不开。对话串里连着的「没接上」收成一行「走近 X N 次，没聊起来」，左栏卡片写开场没接上几次。
- 统计页「玩家怎么回话」按居民、猫分开列各来源占比和开场接上率；「回话方式和对话长度」按整段怎么回（只打字 / 只点按钮 / 都有）和第一句怎么回，列一段里对居民或对猫说了几句、5 句以上的占比和时长。只是相关，不能说明换一种回话方式就会聊得更久。

## 自动标出的硬伤（玩家对话）

`ai_kinds.flags_of` 只看玩家能看到的文字：

| 硬伤 | 规则 |
| --- | --- |
| 格式泄漏 | 含 `<speak …>` 这类标签、`tool_call`、代码块或 JSON |
| 括号动作 | 括号里 1–20 个字，如「（小声）」 |
| 超长 | 快速回复和驿站超过 30（中文按字符，含标点；英文按词），居民超过 44 |
| emoji / 繁体字 | 出现 emoji，或常见的繁体专用字 |
| 空回复 | 没有任何可见文字 |
| 叫了主人 | 居民和驿站的 prompt 都禁止这么叫；猫的称呼由玩家设定，不查 |

只是自动初筛：是否真的有问题，以人工打标为准。

玩家、客户端版本、平台、是否开发版取自请求头 `X-User-ID`、`X-Client-Version`、`X-Client-Platform`、`X-Is-Development-Build`；`anonymous_user` 一律算开发。时间是 router 容器时钟（UTC），页面按北京时间显示。

## 成本

按 Unity `LlmTokenPricing` 同一份单价（美元 / 百万 token，2026-09-15 核对）：
- `gemini-3.5-flash-lite`：输入 0.30、缓存 0.03、输出 2.50。
- `gemini-3.1-flash-lite`：输入 0.25、缓存 0.025、输出 1.50。

其他模型显示「未定价」，不套价格。汇率 `THEATER_USD_TO_CNY`，默认 7.25（与人物监控台一致）。单价变了改 `theater_store.PRICES`，已入库的旧调用不会重算。

## 部署

代码在 `theater_store.py`、`ai_kinds.py`、`theater_ingest.py`、`theater_views.py`、`theater_static/`：
- 改了页面或接口：重建 `developer-admin`。
- 改了识别或导入：重建 `theater-ingest`。
- 改了 Caddyfile：重载 caddy。

```bash
sudo docker compose -f docker-compose.monitoring.yml up -d --build developer-admin theater-ingest
```

测试依赖 Linux（`developer_admin` 用 `fcntl`），在服务器上用镜像跑：

```bash
docker run --rm -v "$PWD":/w -w /w --entrypoint sh router-developer-admin -c 'pip install -q pytest; python -m pytest -q tests/test_theater_monitor.py tests/test_ai_calls.py'
```

## 成本总览（`?tab=cost`）

每一次 AI 调用都记一行账（不存正文），按人民币算钱，按北京时间切日。代码在 `llm_ledger.py`，数据在 `data/llm_ledger.sqlite3`。

### 账从哪来

| 来源 | 怎么进账 | 说明 |
| --- | --- | --- |
| router 的 Gemini 调用 | `theater-ingest` 每 60 秒扫 `output/`，**每一条**都记（后台生成不抽样），失败的（429 等）也记 | 原始日志在服务器上只留几小时（NAS 备份完就删），所以要靠这个循环及时读 |
| 过去 30 天 | 第一次运行时从 `conversations.db` 补一次（`INSERT OR IGNORE`，不覆盖日志读到的） | 那张表没有模型列，按 `LLM_BACKFILL_MODEL`（默认 `gemini-3.5-flash-lite`）计价，`assumed_model=1`，页面上有提示 |
| catgen（人物生成 / 猫皮生成） | NAS 上 `paw-router-catgen-costs.timer` 每 10 分钟跑 `deploy/nas/catgen_cost_sync.py --push`，经 SSH 原子替换 `data/catgen_costs.jsonl`，下一轮导入 | 成本用 catgen 自己算的 `metrics.estimatedCost.totalCny`（Codex token + Meowa 生图积分）；没存的老订单用 catgen 的 `summarizeJobMetrics` 现算，和 catgen 页面一致。IP、玩家名、账号 key 不离开 NAS |
| Jev | 还没接 | 线上目前不调用 Jev；以后接进 router 后按 `provider=jev` 记 |

- 价格在 `llm_ledger.PRICES`（带生效日期，改价不改历史）。没有价格的模型照样记账，`cost_cny` 为空，页面顶部和异常里都会提示。
- 类别：先用小剧场和 `ai_kinds` 的 `prompt_cache_key` 规则，认不出再看强制的工具名（`TOOL_KIND`、猫的决策工具）。改了规则就把 `llm_ledger.CLASSIFIER` 加一。

### 页面

- 顶部数字：今日成本（和按目前速度估的全天）、昨日（比上周同日）、近 7 天日均、今日人均、今日调用和失败率、缓存命中率、Jev 接管次数。
- 每日成本：7 / 30 / 90 天柱状图，按分组（玩家对话、小剧场、猫自己行动、后台记忆、岛屿日记、角色生成、其他）堆叠，▼ 标出改动日期（`llm_ledger.ANNOTATIONS`）。
- 分类明细：今天 / 昨天 / 7 天 / 30 天，每类的调用、玩家、token、缓存率、成本、占比、单次成本、P50/P90 耗时、失败率、比上期。点一行跳到「调用」里看这一类的原文（后台生成只有抽样）。
- 玩家消耗榜：某一天花得最多的 20 位；「每小时调用成本」只算 Gemini 调用，标红的多半是循环在空转。点一行展开当天流水，3 分钟内连续的同类调用合并成一行。
- 正式版 / 开发版 / 全部 可切换，默认只看正式版。

### 异常和飞书

`theater-ingest` 每一轮都检查今天的异常，新出现的合成一条消息发到 `FEISHU_CHAT_ID`（同一条只发一次，记在 `alerts` 表）；每天 `LLM_COST_REPORT_HOUR`（默认 9 点）发前一天的成本日报。

| 规则 | 阈值（环境变量） |
| --- | --- |
| 同一玩家、同一类别、同一小时调用过多 | `LLM_ALERT_LOOP_PER_HOUR`，默认 60 |
| 某类今天的成本超过近 7 天日均的若干倍，且至少若干元 | `LLM_ALERT_SPIKE_RATIO` 2、`LLM_ALERT_SPIKE_MIN_CNY` 5 |
| Gemini 单次输入过大 | `LLM_ALERT_BIG_INPUT`，默认 50,000 token |
| 某类失败率过高（至少 20 次） | `LLM_ALERT_ERROR_RATE`，默认 0.2 |
| 没有价格的模型 | 有就报 |
| 按目前速度今天会超预算 | `LLM_DAILY_BUDGET_CNY`，默认 0 = 不设 |

`LLM_COST_FEISHU=false` 可以关掉发送。第一次运行时补完历史，会把当时已有的异常记成「已发」，不会一上线就刷屏。
