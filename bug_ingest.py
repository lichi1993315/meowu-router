"""Read the two /error_log stores and retain distinct reports for verified release packages."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import bug_store as store

SECRET = re.compile(r'''(?ix)
   (?:bearer\s+)[A-Za-z0-9._~+/=-]+
 | (?:\b(?:authorization|cookie|set-cookie)\s*[:=]\s*)[^\r\n]+
 | (?:\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|password|secret|token|signature)\b["']?\s*[:=]\s*["']?)[^\s,"';&}]+
 | \b(?:sk-[a-z\d_-]{12,}|eyJ[a-z\d_-]+\.eyJ[a-z\d_-]+\.[a-z\d_-]+)
 | (?<=://)[^/\s:@]+:[^/\s@]+@
''')
RUN = re.compile(r'^run=\S+ phase=(\S+) count=(\d+)\s*\n')
FRAME = re.compile(r'^\s*(?:at\s+)?(?:[\w+<>\`$-]+[.:/])+[\w+<>\`$-]+\s*\(')
LOCATION = re.compile(r'\s*\(at\s+[^\n]*?\)|\s*\[0x[\da-fA-F]+\]|\s+in\s+[^\n]+:line\s+\d+')
VOLATILE = re.compile(r'\b0x[\da-fA-F]{5,}\b|\b[\da-fA-F]{8}-(?:[\da-fA-F]{4}-){3}[\da-fA-F]{12}\b|(?<=instanceID=)-?\d+', re.I)
ENV_KEYS = ('platform','unity_version','application_version','build_hash','locale','graphics_device_type',
            'graphics_device_name','device_model','operating_system','network_role','host','client','server','player_count')
COVERAGE = '仅覆盖已读取并保留的诊断库、JSONL 及显式回补的记录；历史已清理期间可能缺失。'


def clean(value, limit=12000):
    if not isinstance(value, (str,int,float,bool)):
        return ''
    return SECRET.sub('[已脱敏]', str(value)).replace('\x00','')[:limit].strip()


def digest(*parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def version_key(version):
    return version.removeprefix('unity-')


def timestamp(value):
    try:
        text = re.sub(r'\.(\d+)(?=Z|[+-]|$)', lambda m: '.'+m[1][:6].ljust(6,'0'), str(value))
        stamp = datetime.fromisoformat(text.replace('Z', '+00:00'))
        if not stamp.tzinfo:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc).isoformat(timespec='microseconds')
    except (ValueError, OverflowError):
        return ''


def apply_releases(db, entries):
    for channel in store.CHANNELS:
        row = entries.get(channel, {})
        if not isinstance(row, dict):
            raise ValueError('版本确认文件格式错误')
        checked = timestamp(row.get('checked_at'))
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(checked)).total_seconds() if checked else None
        fresh = age is not None and -300 < age <= 2700
        confirmed = row.get('confirmed') is True and bool(row.get('version') and row.get('evidence'))
        prev = db.execute('SELECT * FROM bug_releases WHERE channel=?',(channel,)).fetchone()
        old = store.state(db, 'confirmed_'+channel, {})
        if confirmed and (not old or checked >= old.get('checked_at','')):
            old = dict(version=row['version'],evidence=row['evidence'],checked_at=checked)
            store.set_state(db,'confirmed_'+channel,old)
            db.execute('INSERT OR IGNORE INTO bug_known_versions VALUES (?,?)',(channel, old['version']))
        ok = confirmed and fresh and old.get('version') == row.get('version')
        evidence = old.get('evidence','')
        if not ok:
            evidence = ('最后确认 '+old.get('checked_at','')+' '+evidence+'；' if old else '') + (
                '确认结果已过期' if confirmed else clean(row.get('evidence') or '公开版本待确认', 500))
        db.execute('INSERT OR REPLACE INTO bug_releases VALUES(?,?,?,?,?)',
                   (channel, old.get('version',''),int(ok),checked or (prev['checked_at'] if prev else ''),evidence))


def best_http_diagnostic(message):
    """Decode only diagnostic fields. Old BestHTTP previews may end inside a wire/header dump."""
    if not message.startswith('{"tid":'):
        return None
    match = re.search(r'"div"\s*:\s*"([\w.]+)"',message)
    if not match:
        return None
    division = match[1]
    decoder = json.JSONDecoder()
    exceptions = re.search(r'"ex"\s*:\s*(?=\[)',message)
    errors = []
    if exceptions:
        try:
            errors, _ = decoder.raw_decode(message, exceptions.end())
        except ValueError:
            pass
    if isinstance(errors,list) and errors and isinstance(errors[0],dict):
        first = errors[0]
        cause = clean(first.get('msg') or first.get('type'),600)
        trace = clean(first.get('stack'),8000)
        if cause:
            # ex is independent of the logger's thread ID, wire dumps and request context.
            return f'{division}: {cause}',trace,division
    if division == 'HTTP2Stream' and re.search(r'"msg"\s*:\s*"\[\d+\] ProcessIncomingFrames - Header Frames:',message):
        # A clipped frame dump proves the operation, but may have hidden the actual exception.
        return 'HTTP2Stream.ProcessIncomingFrames 处理 Header Frames 时报错（异常详情缺失）','',division
    return f'{division} 报错（缺少可解析的异常详情）','',division

def prepare(record, source, key, versions):
    p = record.get('payload',record.get('body'))
    h = {str(k).lower():v for k,v in (record.get('headers') or {}).items()}
    if not isinstance(p,dict):
        raise ValueError('错误报告缺少结构化 payload')
    env = p.get('runtime_environment') or {}
    v = clean(h.get('x-client-version') or p.get('client_version') or env.get('client_version'),180)
    match = versions.get(version_key(v))
    if not match or str(p.get('is_development_build','')).lower() in ('true','1') or 'editor' in str(
            p.get('client_platform','')).lower() or 'editor' in str(env.get('platform','')).lower():
        return None
    channel, version = match
    received = timestamp(record.get('received_at') or record.get('timestamp'))
    occurred = timestamp(p.get('timestamp'))
    player = clean(h.get('x-user-id') or p.get('user_id') or p.get('player_id') or record.get('user_id'),250)
    if player.lower() in ('anonymous','unknown','none','null'):
        player = ''
    session = clean(h.get('x-session-id') or p.get('session_id') or p.get('run_id'),250)
    preview = clean(p.get('message') or p.get('error') or p.get('exception'),20000)
    header = RUN.match(preview)
    if header:
        preview = preview[header.end():]
    preview_lines = preview.splitlines()
    frame_at = next((i for i,line in enumerate(preview_lines) if FRAME.match(line)),len(preview_lines))
    message = clean(p.get('error_message')) or '\n'.join(preview_lines[:frame_at]).strip()
    classification = clean(p.get('classification') or p.get('reason') or p.get('error_reason'),200)
    message = message or classification or '未知错误'
    stack = clean(p.get('stack_trace') or p.get('stack') or p.get('stacktrace')) or '\n'.join(preview_lines[frame_at:])
    vendor = best_http_diagnostic(message)
    if vendor:
        message, stack, vendor_module = vendor
    if store.is_filtered_diagnostic(message):
        return None
    frames = [LOCATION.sub('',line).strip() for line in stack.splitlines() if FRAME.match(line)]
    business = [line for line in frames if not re.match(r'^(at\s+)?(?:System|UnityEngine|Unity\.Collections)\.',line)]
    sig_frames = (business or frames)[:3]
    normal = ' '.join(VOLATILE.sub('<id>',message).split())
    # Retried legacy submissions carrying the same original timestamp are one report.
    # No timestamp means separate physical records; a symptom alone cannot prove a retry.
    rid = p.get('report_id')
    if rid:
        source_key = digest('report',player,rid)
    elif source == 'feishu_receipt' and record.get('message_id'):
        source_key = digest(source,record['message_id'])
    elif occurred:
        source_key = digest('legacy',player,session,version,occurred,preview)
    else:
        source_key = digest(source,record.get('message_id') or key)
    # Addressables emits identifiable failures even in builds that strip every stack frame.
    asset = re.search(r"(?:Key\s*[=:]\s*['\"]?|(?:Unable|Failed) to load (?:asset|sprite)\s*[:=]?\s*['\"]?)(Assets/[^\s,\"'<>;]+)", message, re.I)
    resource = asset.group(1).rstrip(').]') if asset else ''
    exception = re.search(r'\b([\w.]+(?:Exception|Error))\b', message)
    signature = [classification,normal,sig_frames]
    if not sig_frames and resource:
        signature = [classification,exception.group(1) if exception else normal,resource]
    elif not sig_frames and not (
            vendor and 'Header Frames' in message
            or re.fullmatch(r"Skin can't found: [\w.-]{1,120}",message)):
        signature.append(source_key)
    fingerprint = digest(*signature)
    frame_method = re.search(r'(?:at\s+)?([\w.]+)[.:][\w<>]+\s*\(',sig_frames[0]) if sig_frames else None
    module = frame_method.group(1).split('.')[-1] if frame_method else classification or '待定位'
    if vendor:
        module = vendor_module
    fatal = classification in ('native_crash','managed_fatal')
    ctx = {k:clean(p[k],400) for k in ('scene','scene_name','phase','current_task_title','classification') if p.get(k)}
    for key_env in ('runtime_environment','client_environment','server_environment'):
        item = p.get(key_env) or {}
        if isinstance(item,dict):
            values = {k:clean(item[k],400) for k in ENV_KEYS if k in item}
            if values:
                ctx[key_env] = values
    if source == 'feishu_receipt' and record.get('message_id'):
        ctx['回补消息 ID'] = clean(record['message_id'],100)
    if header:
        ctx['reported_count'] = int(header.group(2)[:12])
        ctx.setdefault('phase',header.group(1)[:250])
    if resource:
        ctx['资源键'] = resource
    if not sig_frames and source_key in signature:
        ctx['归类'] = '缺少可识别栈帧，保留为独立样本，待人工核对相似报告'
    # Match a recovered notification only with the exact source report that generated it.
    # Use the Router receipt timestamp (including microseconds) and original preview, never player identity alone.
    receipt_key = digest(player,session,version,received,occurred,preview[:350]) if received and occurred else ''
    return dict(key=source_key, fingerprint=fingerprint, receipt_key=receipt_key, source=source, player=player,
                session=session,channel=channel,version=version,occurred=occurred,received=received,
                message=message,stack=stack,context=ctx,title=message.splitlines()[0][:180],module=module,
                priority='P1' if fatal else 'P2',
                classification_reason='诊断分类为进程崩溃，待复核影响' if fatal else '生产错误，影响与可复现性待研判')


def consume(db, record, source, key, versions):
    item = prepare(record,source,key,versions)
    if not item:
        return 0
    if item['receipt_key']:
        alias = 'receipt/'+item['receipt_key']
        known = store.state(db,alias)
        if known and (known['source']=='feishu_receipt' or source=='feishu_receipt'):
            if source != 'feishu_receipt' and known['source']=='feishu_receipt':
                # Replace the receipt preview by the more complete original report and map future retries.
                db.execute('UPDATE bug_samples SET key=?, source=?, message=?,stack=?,context=? WHERE key=?',
                           (item['key'],source,item['message'],item['stack'],json.dumps(item['context'],ensure_ascii=False),known['key']))
                db.execute('UPDATE bugs SET revision=revision+1 WHERE id=(SELECT bug_id FROM bug_samples WHERE key=?)',(item['key'],))
                store.set_state(db,alias,dict(key=item['key'],source=source))
            return 0
        store.set_state(db,alias,dict(key=item['key'],source=source))
    return int(store.add_sample(db,item))


def scan(db,directory,versions,recovery=None):
    added = 0
    errors = []
    if not directory.is_dir():
        raise FileNotFoundError('错误目录无法读取')
    # Include version set in cursors: when a new public package is confirmed, reread old arrivals.
    generation = digest(sorted(versions.items()))
    database = directory/'diagnostic_reports.sqlite3'
    if database.exists():
        with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True,timeout=10)) as src:
            count, earliest, latest = src.execute('SELECT count(*),min(received),max(received) FROM reports').fetchone()
            extent = lambda value: datetime.fromtimestamp(value, timezone.utc).isoformat(timespec='seconds') if value is not None else '—'
            store.set_state(db, 'diagnostic_extent', f'当前诊断库 {count} 条（全部版本），接收范围 {extent(earliest)} 至 {extent(latest)}。')
            # A deleted/recreated source may reuse its prior inode. Verify the final source ID as well.
            token = [database.stat().st_dev,database.stat().st_ino,generation]
            prev = store.state(db,'diagnostic_cursor',{})
            start = 0
            if prev.get('token') == token:
                last = src.execute('SELECT id FROM reports WHERE rowid=?',(prev['rowid'],)).fetchone()
                if last and last[0]==prev['id']:
                    start=prev['rowid']
            # Persist malformed row IDs separately, so later valid reports continue to arrive.
            pending = store.state(db,'diagnostic_failed',{}) if start else {}
            def read_row(rowid,identity,body,advance):
                nonlocal added
                failed = False
                try:
                    with db:
                        added += consume(db,json.loads(body),'diagnostic',identity,versions)
                except (ValueError,TypeError,AttributeError) as exc:
                    failed = True
                    errors.append(f'diagnostic row {rowid}: {type(exc).__name__}')
                changed = (str(rowid) in pending) != failed
                if failed:
                    pending[str(rowid)] = identity
                else:
                    pending.pop(str(rowid),None)
                with db:
                    if changed:
                        store.set_state(db,'diagnostic_failed',pending)
                    if advance:
                        store.set_state(db,'diagnostic_cursor',dict(token=token,rowid=rowid,id=identity))
            if not start:
                with db:
                    store.set_state(db,'diagnostic_failed',{})
            for rowid, last_id in list(pending.items()):
                row = src.execute('SELECT rowid,id,body FROM reports WHERE rowid=? AND id=?',(rowid,last_id)).fetchone()
                if row:
                    read_row(*row,False)
                else:
                    errors.append(f'diagnostic row {rowid}: 来源已清理，无法重试')
            for row in src.execute('SELECT rowid,id,body FROM reports WHERE rowid>? ORDER BY rowid',(start,)):
                read_row(*row,True)
    for root,source in [(directory,'JSONL')] + ([(recovery,'feishu_receipt')] if recovery else []):
        if not root.is_dir():
            raise FileNotFoundError('回补目录无法读取')
        for file in sorted(root.glob('*.jsonl')):
            try:
                st=file.stat()
                stamp=f'{st.st_ino}:{st.st_size}:{st.st_mtime_ns}:{generation}'
                previous=db.execute('SELECT stamp FROM bug_file_checkpoints WHERE path=?',(str(file),)).fetchone()
                if previous and previous[0]==stamp:
                    continue
                with db, file.open(encoding='utf-8') as lines:
                    for i,line in enumerate(lines):
                        if not line.strip():
                            continue
                        added += consume(db,json.loads(line),source,f'{file.name}:{i}',versions)
                    db.execute('INSERT OR REPLACE INTO bug_file_checkpoints VALUES (?,?)',(str(file),stamp))
            except (ValueError,OSError) as exc:
                errors.append(f'{file.name}: {type(exc).__name__}')
    if errors:
        raise ValueError(f'{len(errors)} 项读取失败：'+', '.join(errors[:6]))
    return added


def run(db, directory, releases, recovery=None):
    path = db.execute("PRAGMA database_list").fetchone()['file']
    if not path:
        return _run(db,directory,releases,recovery)
    with open(path+'.ingest.lock','a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return dict(status='busy',error='已有采集运行中',at=store.now())
        return _run(db,directory,releases,recovery)


def _run(db, directory, releases, recovery=None):
    previous=store.state(db,'ingest',{})
    stamp=store.now()
    status=dict(status='ok',at=stamp,last_success=previous.get('last_success',''),error='',coverage=COVERAGE)
    try:
        try:
            manifest=json.loads(releases.read_text(encoding='utf-8'))
        except (OSError,ValueError):
            with db:
                apply_releases(db,{})
            raise ValueError('公开版本清单无法读取')
        with db:
            apply_releases(db,manifest)
        versions={version_key(v):(channel,v) for channel,v in db.execute('SELECT channel,version FROM bug_known_versions')}
        added=scan(db,directory,versions,recovery)
        extent = store.state(db,'diagnostic_extent','') if (directory/'diagnostic_reports.sqlite3').exists() else '当前诊断库尚未创建。'
        status.update(last_success=stamp,added=added,coverage=COVERAGE + extent)
    except (OSError,ValueError,sqlite3.Error,TypeError,AttributeError) as exc:
        status.update(status='error',error=clean(str(exc),400))
    with db:
        store.set_state(db,'ingest',status)
    return status


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',default=os.getenv('BUG_DB_PATH'))
    parser.add_argument('--error-dir',type=Path,default=os.getenv('BUG_ERROR_DIR','/app/output/error_logs'))
    parser.add_argument('--releases',type=Path,default=os.getenv('BUG_RELEASES_PATH','/app/data/bug_releases.json'))
    parser.add_argument('--recovery-dir',type=Path,default=os.getenv('BUG_RECOVERY_DIR'))
    args=parser.parse_args()
    with closing(store.connect(args.db)) as db:
        result=run(db,args.error_dir,args.releases,args.recovery_dir)
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result['status']=='ok' else 1


if __name__=='__main__':
    sys.exit(main())
