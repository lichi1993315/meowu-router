# 原始调用日志备份到工作机

router 把每次调用写进 `output/<用户>/*.jsonl`。这些原始日志**只在工作机有校验过的副本之后才会从服务器删除**；没备份的一律留着，不管多旧、磁盘多紧。

## 流程

1. 工作机（`Jesse-Meowjito-Office`）的计划任务 `router-log-backup` 每 30 分钟运行 `tools/pull_output_backup.py`。
2. 脚本 ssh 到服务器跑 `python3 output_backup.py pending`，拿到还没备份的日志（路径、大小、修改时间、SHA-256；最近 2 分钟写的先不拿）。
3. 用 tar 打包传回，存成 `D:/router-log-backup/<年>/<月>/output-<北京时间>.tar.gz`，并逐个文件核对 SHA-256。
4. 核对通过的发回 `output_backup.py ack`，服务器在 `data/output_backup.sqlite3` 记一条回执（路径、大小、修改时间、SHA-256）。
5. `output-retention`（`cleanup_output_retention.py`）按 30 天、20G 上限、10G 最低空闲删日志时，只删有回执且大小、修改时间都没变的文件。会被续写的日志（`session-*.jsonl`）变了就算没备份，下一轮重新拷。

工作机上 `D:/router-log-backup/index.jsonl` 每行记一个文件在哪个包里；`pull.log` 记每轮的数量和失败原因。

`output/` 下的数据库（`feedback.sqlite3`、`error_logs/diagnostic_reports.sqlite3` 及其 `-wal`/`-shm`）是在用的数据，不备份也不删。

## 看状态

```bash
ssh aliyun-us 'cd /root/develop/router && python3 output_backup.py status'
```

`pending` 是服务器上还没备份的日志数，`oldest_pending_hours` 是最老一条等了多久。工作机关机期间日志会在服务器上攒着（约 10 MB / 小时），开机后下一轮分批补齐。`output-retention` 的日志里出现「Kept … not backed up」说明它想腾空间但被拦下了。

## 工作机上的计划任务

```powershell
schtasks /Create /TN router-log-backup /SC MINUTE /MO 30 /TR "C:\Python314\pythonw.exe D:\develop\meowu-router\tools\pull_output_backup.py" /F
schtasks /Run /TN router-log-backup
```

用 `pythonw` 不弹窗。需要本机 `ssh aliyun-us` 免密可用（Windows 自带的 OpenSSH 读同一份 `~/.ssh/config`）。换备份位置用 `--dest` 或环境变量 `ROUTER_BACKUP_DIR`。

## 历史

2026-11-16 起服务器空闲空间低于 10G，旧的空闲空间保护每小时把 `output/` 几乎清空，原始日志只能留约 1 小时；这期间的日志已无法找回。2026-12-01 改成先备份后清理。
