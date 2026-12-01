# 原始调用日志备份到 NAS

router 把每次调用写进 `output/<用户>/*.jsonl`。这些原始日志**只在 NAS 有校验过的副本之后才会从服务器删除**；没备份的一律留着，不管多旧、磁盘多紧。做法和 NAS 上其他 router 归档（`/home/pc/hdd/router-archive`，退出快照、SQLite 明细、旧备份）一致：NAS 主动拉取，落盘回读校验后才允许服务器删。

## 流程

1. NAS（`pc-Z690`，`ssh nas`）的 systemd 用户定时器 `paw-router-output-logs.timer` 每 10 分钟（02、12、22…分）运行 `tools/pull_output_backup.py`。代码跑在专用的干净 clone `/home/pc/hdd/develop/meowu-router-log-backup`（跟踪 `main`），单元文件在本仓库 `deploy/nas/`。
2. 脚本经 SSH 别名 `paw-router-analytics` 在服务器跑 `python3 output_backup.py pending`，拿到还没备份的日志（路径、大小、修改时间、SHA-256；最近 2 分钟写的先不拿）。
3. 用 tar 打包传回，存成 `/home/pc/hdd/router-archive/output-logs/<年>/<月>/output-<北京时间>.tar.gz`，并逐个文件核对 SHA-256。
4. 核对通过的发回 `output_backup.py ack`，服务器在 `data/output_backup.sqlite3` 记一条回执（路径、大小、修改时间、SHA-256）。
5. `output-retention`（`cleanup_output_retention.py`）按 30 天、20G 上限、10G 最低空闲删日志时，只删有回执且大小、修改时间都没变的文件。会被续写的日志（`session-*.jsonl`）变了就算没备份，下一轮重新拷。

`output-logs/index.jsonl` 每行记一个文件在哪个包里；`pull.log` 记每轮的数量和失败原因。NAS 备份盘剩余不足 20 GiB 时脚本报错不拉（与其他归档同一下限），服务器上的日志照样留着。

`output/` 下的数据库（`feedback.sqlite3`、`error_logs/diagnostic_reports.sqlite3` 及其 `-wal`/`-shm`）是在用的数据，不备份也不删。

## 看状态

```bash
ssh aliyun-us 'cd /root/develop/router && python3 output_backup.py status'
ssh nas 'systemctl --user list-timers paw-router-output-logs.timer; tail -5 /home/pc/hdd/router-archive/output-logs/pull.log'
```

`pending` 是服务器上还没备份的日志数，`oldest_pending_hours` 是最老一条等了多久。NAS 关机期间日志在服务器上攒着（约 10 MB / 小时），开机后定时器补跑并分批补齐。`output-retention` 的日志里出现「Kept … not backed up」说明它想腾空间但被拦下了。

## 更新与安装（NAS）

```bash
cd /home/pc/hdd/develop/meowu-router-log-backup && git pull --ff-only
cp deploy/nas/paw-router-output-logs.* ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now paw-router-output-logs.timer
```

## 历史

- 2026-11-16 起服务器空闲空间低于 10G，旧的空闲空间保护每小时把 `output/` 几乎清空，原始日志只能留约 1 小时；这期间的日志已无法找回。
- 2026-12-01 改成先备份后清理。当天先在工作机试跑了两轮（293 个日志），随后改为 NAS 拉取，工作机上的包已搬到 `output-logs/` 下。
