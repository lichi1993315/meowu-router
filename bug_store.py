"""Persistent Router bug identity, investigation workflow and read models."""
import json
import os
import re
import sqlite3
from datetime import datetime, timezone

CHANNELS = ('wegame', 'taptap', 'steam_playtest', 'steam_demo')
PRIORITIES = ('P0', 'P1', 'P2', 'P3')
STATUSES = ('待研判', '待补证', '暂缓', '待修复', '修复中', '待验收', '已修复', '已归并')
EDITABLE = ('title', 'module', 'priority', 'reason', 'owner', 'branch', 'commit_sha', 'evidence',
            'merge_state', 'release_state')
TRANSITIONS = {
    '待研判': {'待补证', '暂缓', '待修复'},
    '待补证': {'待研判', '暂缓', '待修复'},
    '暂缓': {'待研判', '待补证', '待修复'},
    '待修复': {'修复中', '待补证', '暂缓'},
    '修复中': {'待修复', '待补证', '暂缓', '待验收'},
    '待验收': {'修复中', '已修复', '待补证'},
    '已修复': {'待研判', '待修复'},
    '已归并': set(),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS bugs (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, module TEXT NOT NULL, priority TEXT NOT NULL,
    message TEXT NOT NULL, status TEXT NOT NULL DEFAULT '待研判', reason TEXT NOT NULL DEFAULT '',
    owner TEXT NOT NULL DEFAULT '', branch TEXT NOT NULL DEFAULT '', commit_sha TEXT NOT NULL DEFAULT '',
    evidence TEXT NOT NULL DEFAULT '', merge_state TEXT NOT NULL DEFAULT '', release_state TEXT NOT NULL DEFAULT '',
    merged_into TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS bug_signatures (fingerprint TEXT PRIMARY KEY, bug_id TEXT NOT NULL REFERENCES bugs(id));
CREATE TABLE IF NOT EXISTS bug_samples (
    key TEXT PRIMARY KEY, bug_id TEXT NOT NULL REFERENCES bugs(id), fingerprint TEXT NOT NULL,
    source TEXT NOT NULL, player TEXT NOT NULL, session TEXT NOT NULL, channel TEXT NOT NULL,
    version TEXT NOT NULL, occurred TEXT NOT NULL, received TEXT NOT NULL, message TEXT NOT NULL,
    stack TEXT NOT NULL, context TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS bug_samples_bug ON bug_samples(bug_id);
CREATE INDEX IF NOT EXISTS bug_samples_version ON bug_samples(version,channel);
CREATE TABLE IF NOT EXISTS bug_history (bug_id TEXT NOT NULL REFERENCES bugs(id), at TEXT NOT NULL,
    actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS bug_history_bug ON bug_history(bug_id);
CREATE TABLE IF NOT EXISTS bug_coverage (bug_id TEXT NOT NULL REFERENCES bugs(id), version TEXT NOT NULL,
    commit_sha TEXT NOT NULL, PRIMARY KEY(bug_id,version));
CREATE TABLE IF NOT EXISTS bug_releases (channel TEXT PRIMARY KEY, version TEXT NOT NULL,
    confirmed INTEGER NOT NULL, checked_at TEXT NOT NULL, evidence TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bug_known_versions (channel TEXT NOT NULL,version TEXT NOT NULL, PRIMARY KEY(channel,version));
CREATE TABLE IF NOT EXISTS bug_state (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bug_file_checkpoints (path TEXT PRIMARY KEY, stamp TEXT NOT NULL);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def is_filtered_diagnostic(message):
    return message.strip().rstrip('!.').casefold() in {
        "http2contentconsumer: ping ack isn't received in time",
        "ping ack isn't received in time",
    }


def connect(path=None):
    db = sqlite3.connect(path or os.getenv('BUG_DB_PATH', '/app/data/router_bugs.sqlite3'), timeout=20)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA journal_mode=WAL')
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bug_file_checkpoints'").fetchone():
        db.executescript(SCHEMA)
    # Apply current triage policy to historical imports without erasing their audit trail.
    db.create_function('filtered_diagnostic', 1, is_filtered_diagnostic, deterministic=True)
    db.executescript("""
        CREATE TEMP VIEW board_samples AS
            SELECT * FROM bug_samples WHERE NOT filtered_diagnostic(message);
        CREATE TEMP VIEW board_bugs AS
            SELECT * FROM bugs b WHERE NOT filtered_diagnostic(b.message)
                OR EXISTS (SELECT 1 FROM board_samples s WHERE s.bug_id=b.id);
    """)
    return db


def state(db, key, default=None):
    row = db.execute('SELECT value FROM bug_state WHERE name=?', (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_state(db, key, value):
    db.execute('INSERT OR REPLACE INTO bug_state VALUES (?,?)', (key, json.dumps(value, ensure_ascii=False)))


def record_history(db, bug_id, actor, action, detail):
    db.execute('INSERT INTO bug_history VALUES (?,?,?,?,?)', (bug_id, now(), actor, action, detail))
    db.execute('UPDATE bugs SET revision=revision+1 WHERE id=?', (bug_id,))


def create_bug(db, title, module, message, priority):
    n = db.execute('SELECT coalesce(max(rowid),0)+1 FROM bugs').fetchone()[0]
    bug_id = f'BUG-{n:06d}'
    db.execute('INSERT INTO bugs(id,title,module,message,priority) VALUES(?,?,?,?,?)',
               (bug_id, title, module, message, priority))
    return bug_id


def add_sample(db, item):
    """Caller holds the write transaction. Source key and fingerprint have separate semantics."""
    if db.execute('SELECT 1 FROM bug_samples WHERE key=?', (item['key'],)).fetchone():
        return False
    group = db.execute('SELECT bug_id FROM bug_signatures WHERE fingerprint=?', (item['fingerprint'],)).fetchone()
    if group:
        bug_id = group[0]
    else:
        bug_id = create_bug(db, item['title'], item['module'], item['message'], item['priority'])
        db.execute('INSERT INTO bug_signatures VALUES (?,?)', (item['fingerprint'], bug_id))
        record_history(db, bug_id, 'Router', '新建', item['classification_reason'])
    db.execute("""INSERT INTO bug_samples VALUES (:key,:bug_id,:fingerprint,:source,:player,:session,
        :channel,:version,:occurred,:received,:message,:stack,:context)""",
               {**item, 'bug_id': bug_id, 'context': json.dumps(item['context'], ensure_ascii=False)})
    db.execute('UPDATE bugs SET revision=revision+1 WHERE id=?', (bug_id,))
    if db.execute("""SELECT 1 FROM bug_coverage c JOIN bugs b ON c.bug_id=b.id AND c.commit_sha=b.commit_sha
                     WHERE b.id=? AND c.version=? AND b.status='已修复'""", (bug_id, item['version'])).fetchone():
        db.execute("""UPDATE bugs SET status='待研判',reason=?,owner='' WHERE id=?""",
                   ('已确认含修复版本再次命中：' + item['version'], bug_id))
        record_history(db, bug_id, 'Router', '复发', item['version'] + ' / ' + item['key'])
    return True


SUMMARY = """SELECT b.*, count(s.key) reports,count(DISTINCT nullif(s.player,'')) players,
    count(DISTINCT CASE WHEN s.session!='' THEN json_array(s.player,s.session) END) sessions,
    count(CASE WHEN s.player='' THEN 1 END) anonymous,
    coalesce(min(nullif(coalesce(nullif(s.occurred,''),s.received),'')),'') first_seen,
    coalesce(max(nullif(coalesce(nullif(s.occurred,''),s.received),'')),'') last_seen,
    coalesce(group_concat(DISTINCT s.channel),'') channels, coalesce(group_concat(DISTINCT s.version),'') versions
    FROM board_bugs b LEFT JOIN board_samples s ON s.bug_id=b.id"""


def list_bugs(db, **filters):
    tests, args = [], []
    for key in ('id', 'status', 'priority', 'module'):
        if filters.get(key):
            tests.append('b.' + key + '=?')
            args.append(filters[key])
    if filters.get('q'):
        tests.append('(instr(b.id,?) OR instr(b.title,?) OR instr(b.message,?))')
        args.extend([filters['q']] * 3)
    # Apply all sample filters to the same report, including the counts displayed.
    for key in ('channel', 'version', 'player', 'session'):
        if filters.get(key):
            tests.append('s.' + key + '=?')
            args.append(filters[key])
    if filters.get('latest'):
        tests.append('EXISTS (SELECT 1 FROM bug_releases r WHERE r.version=s.version AND r.channel=s.channel)')
    where = ' WHERE ' + ' AND '.join(tests) if tests else ''
    order = " GROUP BY b.id ORDER BY b.status IN ('已修复','已归并','暂缓'), b.priority, players DESC, reports DESC,b.id"
    return [dict(row) for row in db.execute(SUMMARY + where + order, args)]


def get_bug(db, bug_id):
    rows = list_bugs(db, id=bug_id)
    if not rows:
        return None
    bug = rows[0]
    bug['samples'] = []
    for row in db.execute('SELECT * FROM board_samples WHERE bug_id=? ORDER BY received DESC,key', (bug_id,)):
        sample = dict(row)
        sample['context'] = json.loads(sample['context'])
        bug['samples'].append(sample)
    bug['history'] = [dict(row) for row in db.execute(
        'SELECT at,actor,action,detail FROM bug_history WHERE bug_id=? ORDER BY rowid DESC', (bug_id,))]
    return bug


def health(db):
    releases = []
    for channel in CHANNELS:
        row = db.execute("""SELECT r.*, (SELECT count(*) FROM board_samples s WHERE s.version=r.version
            AND s.channel=r.channel) reports FROM bug_releases r WHERE channel=?""", (channel,)).fetchone()
        releases.append(dict(row) if row else dict(channel=channel, version='', confirmed=False, checked_at='',
                                                  evidence='尚未确认', reports=0))
    return dict(releases=releases, ingest=state(db, 'ingest', {}))


def update_bug(db, bug_id, action, actor, **fields):
    """Atomic compare-and-set; claim via transition to 修复中 plus owner and expected revision."""
    with db:
        db.execute('BEGIN IMMEDIATE')
        bug = db.execute('SELECT * FROM bugs WHERE id=?', (bug_id,)).fetchone()
        if not bug:
            raise ValueError('Bug 不存在')
        if int(fields.get('revision', -1)) != bug['revision']:
            raise ValueError('记录已更新，请刷新后重试')
        if bug['merged_into']:
            raise ValueError('已归并至 ' + bug['merged_into'])
        reason = str(fields.get('reason', '')).strip()
        if action in ('edit', 'transition'):
            changes = {k: str(fields[k]).strip() for k in EDITABLE if k in fields}
            if 'priority' in changes and changes['priority'] not in PRIORITIES:
                raise ValueError('优先级无效')
            new = {**dict(bug), **changes}
            if action == 'transition':
                status = fields.get('status')
                if status not in TRANSITIONS[bug['status']]:
                    raise ValueError('此状态不允许该流转')
                if status in ('待补证','暂缓','待修复') and not new['reason']:
                    raise ValueError('需要填写判断理由')
                if status == '修复中' and not new['owner']:
                    raise ValueError('需要负责人')
                changes['status'] = new['status'] = status
            if new['status'] in ('待验收','已修复') and not (
                new['branch'] and re.fullmatch(r'[a-fA-F0-9]{7,64}', new['commit_sha']) and new['evidence']
            ):
                raise ValueError('需要修复分支、提交 SHA 和验收证据')
            if not changes or any(len(value) > 8000 for value in changes.values()):
                raise ValueError('字段为空或超长')
            db.execute('UPDATE bugs SET ' + ','.join(k+'=?' for k in changes) + ' WHERE id=?',
                       [*changes.values(), bug_id])
            detail = '；'.join(f'{k}={v}' for k, v in changes.items() if bug[k] != v)
        elif action == 'merge':
            target = str(fields.get('target', '')).strip()
            dest = db.execute('SELECT * FROM bugs WHERE id=?', (target,)).fetchone()
            if not reason or not dest or dest['merged_into'] or target == bug_id:
                raise ValueError('需要有效主单及归并原因')
            db.execute('UPDATE bug_samples SET bug_id=? WHERE bug_id=?', (target, bug_id))
            db.execute('UPDATE bug_signatures SET bug_id=? WHERE bug_id=?', (target, bug_id))
            db.execute("UPDATE bugs SET merged_into=?,status='已归并' WHERE id=?", (target, bug_id))
            record_history(db, target, actor, '归并', bug_id + '：' + reason)
            detail = target + '：' + reason
        elif action == 'split':
            sample = db.execute('SELECT * FROM bug_samples WHERE key=? AND bug_id=?',
                                (fields.get('sample'),bug_id)).fetchone()
            count = db.execute('SELECT count(*) FROM bug_samples WHERE bug_id=?', (bug_id,)).fetchone()[0]
            if not reason or not sample or count <= 1:
                raise ValueError('需要指定待拆分样本和原因，并至少保留一条原单样本')
            new_id = create_bug(db, sample['message'].splitlines()[0][:180], bug['module'],
                                sample['message'], bug['priority'])
            db.execute('UPDATE bug_samples SET bug_id=? WHERE key=?', (new_id, sample['key']))
            if not db.execute('SELECT 1 FROM bug_samples WHERE bug_id=? AND fingerprint=?',
                              (bug_id,sample['fingerprint'])).fetchone():
                db.execute('UPDATE bug_signatures SET bug_id=? WHERE fingerprint=?',(new_id,sample['fingerprint']))
            record_history(db, new_id, actor, '拆分', bug_id + '：' + reason)
            detail = new_id + '：' + reason
        elif action == 'published':
            version = str(fields.get('version', '')).strip()
            if not version or not reason or bug['status'] != '已修复':
                raise ValueError('需要已验收修复、完整包版本及包含提交的证据')
            db.execute('INSERT OR REPLACE INTO bug_coverage VALUES(?,?,?)', (bug_id, version, bug['commit_sha']))
            versions = [row[0] for row in db.execute(
                'SELECT version FROM bug_coverage WHERE bug_id=? AND commit_sha=? ORDER BY version', (bug_id,bug['commit_sha']))]
            db.execute('UPDATE bugs SET release_state=? WHERE id=?', (', '.join(versions), bug_id))
            detail = version + '：' + reason
        else:
            raise ValueError('未知操作')
        record_history(db, bug_id, str(actor), action, detail)
    return get_bug(db, bug_id)
