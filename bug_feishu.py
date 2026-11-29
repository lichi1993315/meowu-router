"""Project the Router bug register into its Feishu Base; the board owns all fields."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from urllib import error, parse, request
import uuid

import bug_store

TEXT = {
    'Bug编号': 'id', '标题': 'title', '模块': 'module', '优先级': 'priority',
    '处理状态': 'status', '代表报错': 'message', '渠道': 'channels', '包版本': 'versions',
    '首次发生': 'first_seen', '最近发生': 'last_seen', '研判理由': 'reason', '负责人': 'owner',
    '修复分支': 'branch', '修复提交': 'commit_sha', '验收摘要': 'evidence',
    '合入状态': 'merge_state', '发布状态': 'release_state',
}
NUMBERS = {'影响玩家数': 'players', '会话数': 'sessions', '报告数': 'reports', '匿名报告数': 'anonymous'}
SCHEMA = """
CREATE TABLE IF NOT EXISTS bug_feishu_map (
    destination TEXT NOT NULL, bug_id TEXT NOT NULL, record_id TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT -1, create_token TEXT NOT NULL,
    PRIMARY KEY(destination,bug_id));
"""
DEFAULT_BOARD = 'https://api.meowuisland.com/bugs'


class FeishuError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(f'Feishu error {code}')


class Client:
    """Use the existing Router tenant binding. Only error codes are persisted/logged."""
    def __init__(self, base, table):
        self.destination = base + '/' + table
        self.url = f'https://meowjito.feishu.cn/base/{base}?table={table}'
        self.path = f'/bitable/v1/apps/{base}/tables/{table}/records'
        self.token = ''

    def api(self, method, path, payload=None, params=None):
        url = 'https://open.feishu.cn/open-apis' + path
        if params:
            url += '?' + parse.urlencode(params)
        headers = {'Content-Type': 'application/json'}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        req = request.Request(url, method=method, headers=headers,
                              data=json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None)
        try:
            with request.urlopen(req, timeout=20) as res:
                data = json.load(res)
        except error.HTTPError as exc:
            try:
                code = json.load(exc)['code']
            except (ValueError, KeyError, TypeError):
                code = exc.code
            raise FeishuError(code) from None
        if data.get('code') != 0:
            raise FeishuError(data.get('code', 'no code'))
        return data

    def login(self):
        secret = {'app_id': os.environ['FEISHU_BOT_API_KEY'], 'app_secret': os.environ['FEISHU_BOT_API_SECRET']}
        self.token = self.api('POST', '/auth/v3/tenant_access_token/internal', secret)['tenant_access_token']

    def records(self, bug_id=None):
        params = {'page_size': 500}
        if bug_id:
            # The bug id originates from our database. Quoting also handles future identifiers safely.
            params['filter'] = 'CurrentValue.[Bug编号]=' + json.dumps(bug_id)
        while True:
            data = self.api('GET', self.path, params=params)['data']
            yield from (data.get('items') or [])
            if not data.get('has_more'):
                return
            cursor = data.get('page_token')
            if not cursor or cursor == params.get('page_token'):
                raise FeishuError('invalid page token')
            params['page_token'] = cursor

    def write(self, fields, record_id, token):
        if record_id:
            data = self.api('PUT', self.path + '/' + record_id, {'fields': fields})
        else:
            data = self.api('POST', self.path, {'fields': fields}, {'client_token': token})
        return data['data']['record']['record_id']


def summary(bug, board, private_ids=()):
    # Only this allowlist crosses the boundary into the shared document. Stack,
    # player, session and full sample context remain on the authenticated board.
    fields = {name: str(bug[key] or '')[:1500] for name, key in TEXT.items()}
    fields['代表报错'] = fields['代表报错'].splitlines()[0][:400] if fields['代表报错'] else ''
    for identifier in private_ids:
        if identifier:
            for name in ('标题', '代表报错', '研判理由', '验收摘要'):
                fields[name] = fields[name].replace(identifier, '[已隐藏]')
    fields.update({name: int(bug[key]) for name, key in NUMBERS.items()})
    for name, target in [('看板详情', bug['id']), ('归并目标', bug['merged_into'])]:
        fields[name] = {'link': board.rstrip('/') + '/' + target, 'text': target} if target else None
    return fields


def field_value(value):
    # Some API surfaces return rich text runs, including for plain text columns.
    if isinstance(value, list):
        return ''.join(str(run.get('text', '')) for run in value if isinstance(run, dict))
    return value if value is not None else ''


def status(db):
    state = bug_store.state(db, 'feishu', {})
    pending = db.execute('SELECT count(*) FROM board_bugs').fetchone()[0]
    if state.get('destination') and db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='bug_feishu_map' AND type='table'"
    ).fetchone():
        pending = db.execute("""SELECT count(*) FROM board_bugs b LEFT JOIN bug_feishu_map m
            ON b.id=m.bug_id AND m.destination=? WHERE m.revision IS NULL OR m.revision!=b.revision""",
                             (state['destination'],)).fetchone()[0]
    return {**state, 'url': state.get('url') or os.getenv('BUG_FEISHU_URL', ''), 'pending': pending}


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sync(db, client, board=DEFAULT_BOARD, audit=False):
    db.executescript(SCHEMA)
    state = bug_store.state(db, 'feishu', {})
    if state.get('destination') != client.destination:
        state = {}
        audit = True
    state.update(destination=client.destination, url=client.url)
    with db:
        bug_store.set_state(db, 'feishu', state)
    jobs = db.execute("""SELECT b.id FROM board_bugs b LEFT JOIN bug_feishu_map m
        ON b.id=m.bug_id AND m.destination=? WHERE ? OR m.revision IS NULL OR m.revision!=b.revision
        ORDER BY b.id""", (client.destination, int(audit))).fetchall()
    if not jobs and not audit:
        return 0
    client.login()
    by_id, by_key = {}, {}
    if audit:
        for row in client.records():
            by_id[row['record_id']] = row
            key = field_value(row.get('fields', {}).get('Bug编号'))
            by_key.setdefault(key, []).append(row)
    changed = 0
    problems = []
    for (bug_id,) in jobs:
        bug = bug_store.list_bugs(db, id=bug_id)[0]
        identifiers = db.execute(
            'SELECT player FROM bug_samples WHERE bug_id=? UNION SELECT session FROM bug_samples WHERE bug_id=?',
            (bug_id, bug_id))
        fields = summary(bug, board, (row[0] for row in identifiers))
        args = (client.destination, bug_id)
        with db:
            db.execute("""INSERT OR IGNORE INTO bug_feishu_map(destination,bug_id,create_token)
                       VALUES(?,?,?)""", (*args, str(uuid.uuid4())))
            binding = db.execute('SELECT * FROM bug_feishu_map WHERE destination=? AND bug_id=?', args).fetchone()
        record_id = binding['record_id']
        try:
            if audit and record_id and record_id not in by_id:
                # The previously acknowledged row was removed. Use a new create token for replacement.
                with db:
                    db.execute("""UPDATE bug_feishu_map SET record_id='',revision=-1,create_token=?
                        WHERE destination=? AND bug_id=?""", (str(uuid.uuid4()), *args))
                binding = db.execute('SELECT * FROM bug_feishu_map WHERE destination=? AND bug_id=?', args).fetchone()
                record_id = ''
            if audit or not record_id:
                matches = by_key.get(bug_id, []) if audit else list(client.records(bug_id))
                if len(matches) > 1 or (matches and record_id and matches[0]['record_id'] != record_id):
                    raise FeishuError('duplicate bug id')
                if matches:
                    record_id = matches[0]['record_id']
            current = by_id.get(record_id, {}).get('fields', {})
            equal = audit and record_id and current.get('最近同步') and all(
                field_value(current.get(k)) == field_value(v) for k, v in fields.items())
            if not equal:
                fields['最近同步'] = stamp()
                record_id = client.write(fields, record_id, binding['create_token'])
                changed += 1
            with db:
                db.execute("""UPDATE bug_feishu_map SET record_id=?,revision=?
                      WHERE destination=? AND bug_id=?""", (record_id, bug['revision'], *args))
        except (FeishuError, OSError, ValueError, KeyError) as exc:
            # Invalid records remain pending without starving independent bugs. A lost create
            # response reuses its durable token and reconciles by business id before retry.
            with db:
                db.execute('UPDATE bug_feishu_map SET revision=-1 WHERE destination=? AND bug_id=?', args)
            problems.append(bug_id + ' ' + (str(exc) if isinstance(exc, FeishuError) else type(exc).__name__))
    if problems:
        raise FeishuError(', '.join(problems[:8]))
    state.update(last_success=stamp(), last_error='')
    if audit:
        state['last_audit'] = time.time()
    with db:
        bug_store.set_state(db, 'feishu', state)
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--audit', action='store_true', help='Also reconcile remote edits and missing rows')
    args = parser.parse_args()
    path = Path(os.getenv('BUG_DB_PATH', '/app/data/router_bugs.sqlite3'))
    client = Client(os.environ['BUG_FEISHU_BASE_TOKEN'], os.environ['BUG_FEISHU_TABLE_ID'])
    delay = 5
    while True:
        # Shared volume lock covers remote API calls, but SQLite writes remain brief.
        with open(str(path) + '.feishu.lock', 'a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if not args.watch:
                    return 2
            else:
                with closing(bug_store.connect(path)) as db:
                    try:
                        previous = bug_store.state(db, 'feishu', {})
                        audit = args.audit or time.time() - previous.get('last_audit', 0) >= 900
                        changes = sync(db, client, os.getenv('BUG_BOARD_URL', DEFAULT_BOARD), audit)
                        if changes or not args.watch:
                            print(f'Feishu synchronized {changes} rows', flush=True)
                        delay = 5
                    except (OSError, FeishuError, sqlite3.Error, ValueError, KeyError) as exc:
                        message = str(exc) if isinstance(exc, FeishuError) else type(exc).__name__
                        state = bug_store.state(db, 'feishu', {})
                        state.update(last_error=message)
                        with db:
                            bug_store.set_state(db, 'feishu', state)
                        print(message, file=sys.stderr, flush=True)
                        if not args.watch:
                            return 1
                        delay = min(300, delay * 2)
        if not args.watch:
            return 0
        time.sleep(delay)


if __name__ == '__main__':
    sys.exit(main())
