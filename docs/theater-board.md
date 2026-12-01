# 小剧场监控台（/theater）

`https://api.meowuisland.com/theater`：看线上 AI 小剧场每次调用的输入 prompt、输出、版本、玩家、耗时和成本，并人工打标。登录用 Bug 看板的账号（`.secrets/bug_admin.json`），会话 cookie 只在 `/theater` 下有效。

## 数据从哪来

- router 把每次 `/chat/completions` 写进 `output/<X-User-ID>/<时间>-<id>.jsonl`（一行 request、一行 response），30 天后由 `cleanup_output_retention.py` 归档删除。
- `theater-ingest` 服务每 60 秒扫一遍 `output/`，把小剧场调用抄进 `data/theater_monitor.sqlite3`，所以监控台和打标不受 30 天清理影响。看过的文件按大小记在 `seen` 表，文件变大才重读；只有请求、10 分钟还没响应的记成「没有收到响应」。
- 打标存在 `labels`（整场）、`line_labels`（单句）、`label_history`（每次改动），重新导入不会覆盖。

## 怎么认出小剧场、版本是什么

| 来源 | 识别 | 版本 |
| --- | --- | --- |
| Unity 玩家端 | `prompt_cache_key` 含 `lumina-live:<sha>` / `lumina-recap:<sha>` / `lumina-guess:<sha>` | Lumina 提示词源提交（取前 12 位） |
| Unity 演后印象（演完后两只猫更新对彼此的看法） | `prompt_cache_key` 含 `pair-impression-v<n>` | `v<n>` |
| Lumina 桌面版 | `prompt_cache_key` 为 `meowu-island-theater:v<n>:<part>` | `v<n>` |
| 其他调用方（如开发机 node 脚本的编剧 / 台词润色 / 演出导演） | 没有 `prompt_cache_key`，且 prompt 开头 60 字含「小剧场」，再按「演出导演 / 台词润色 / 今日汇报 / 编剧」分类 | 无（显示「未标版本」） |

带了别的 `prompt_cache_key` 的调用（日记、居民 agent 等）一律不算，哪怕 prompt 里提到小剧场。改了识别规则就把 `theater_store.CLASSIFIER` 加一：下一轮导入会把日志全部重读一遍，不再算小剧场的调用会删掉（有打标的保留）。

玩家、客户端版本、平台、是否开发版取自请求头 `X-User-ID`、`X-Client-Version`、`X-Client-Platform`、`X-Is-Development-Build`；`anonymous_user` 一律算开发。时间是 router 容器时钟（UTC），页面按北京时间显示。

## 成本

按 Unity `LlmTokenPricing` 同一份单价（美元 / 百万 token，2026-09-15 核对）：`gemini-3.5-flash-lite` 输入 0.30、缓存 0.03、输出 2.50；`gemini-3.1-flash-lite` 0.25 / 0.025 / 1.50。其他模型显示「未定价」，不套价格。汇率 `THEATER_USD_TO_CNY`，默认 7.25（与人物监控台一致）。单价变了改 `theater_store.PRICES`，已入库的旧调用不会重算。

## 部署

代码在 `theater_store.py`、`theater_ingest.py`、`theater_views.py`、`theater_static/`。改了页面或接口重建 `developer-admin`；改了识别或导入重建 `theater-ingest`；改了 Caddyfile 重载 caddy。

```bash
sudo docker compose -f docker-compose.monitoring.yml up -d --build developer-admin theater-ingest
```
