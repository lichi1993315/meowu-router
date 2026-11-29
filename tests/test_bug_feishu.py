import copy

import pytest

import bug_feishu as mirror
import bug_store as store


class FakeBase:
    destination = 'base/table'
    url = 'https://tenant.feishu.cn/base/base'

    def __init__(self):
        self.rows = {}
        self.tokens = {}
        self.lost_response = False

    def login(self):
        pass

    def records(self, key=None):
        for row in self.rows.values():
            if key is None or row['fields']['Bug编号'] == key:
                yield copy.deepcopy(row)

    def write(self, fields, record_id, token):
        if not record_id:
            record_id = self.tokens.setdefault(token, f'rec-{len(self.tokens)}')
        self.rows[record_id] = dict(fields=copy.deepcopy(fields), record_id=record_id)
        if self.lost_response:
            self.lost_response = False
            raise TimeoutError()
        return record_id


def test_ack_loss_restart_and_latest_revision(tmp_path):
    path = tmp_path / 'board.db'
    db = store.connect(path)
    with db:
        bug_id = store.create_bug(db, 'Exception', 'World', 'Failed\nprivate stack', 'P1')
    api = FakeBase()
    api.lost_response = True
    with pytest.raises(mirror.FeishuError):
        mirror.sync(db, api)
    assert mirror.status(db)['pending'] == 1
    db.close()
    db = store.connect(path)
    with db:
        db.execute("UPDATE bugs SET status='修复中',revision=revision+1 WHERE id=?", (bug_id,))
    mirror.sync(db, api)
    assert len(api.rows) == 1
    row = next(iter(api.rows.values()))['fields']
    assert row['处理状态'] == '修复中'
    assert row['代表报错'] == 'Failed'
    assert row['看板详情']['link'].endswith('/bugs/' + bug_id)
    assert mirror.status(db)['pending'] == 0
    assert mirror.sync(db, api) == 0
    assert mirror.sync(db, api, audit=True) == 0
    db.close()


def test_periodic_reconcile_and_merged_target(tmp_path):
    db = store.connect(tmp_path / 'board.db')
    with db:
        current = store.create_bug(db, 'A', 'App', 'Failure', 'P2')
        old = store.create_bug(db, 'B', 'App', 'Failure', 'P2')
        db.execute("UPDATE bugs SET status='已归并',merged_into=? WHERE id=?", (current, old))
    api = FakeBase()
    mirror.sync(db, api)
    old_row = next(r for r in api.rows.values() if r['fields']['Bug编号'] == old)
    assert old_row['fields']['归并目标']['link'].endswith('/bugs/' + current)
    old_row['fields']['处理状态'] = '手工修改'
    del api.rows[next(k for k, r in api.rows.items() if r['fields']['Bug编号'] == current)]
    mirror.sync(db, api, audit=True)
    assert len(api.rows) == 2
    assert api.rows[old_row['record_id']]['fields']['处理状态'] == '已归并'
    db.close()


def test_duplicate_remote_key_blocks_second_copy(tmp_path):
    db = store.connect(tmp_path / 'board.db')
    with db:
        key = store.create_bug(db, 'A', 'App', 'Failure', 'P2')
    api = FakeBase()
    for i in range(2):
        api.write({'Bug编号': key}, '', str(i))
    with pytest.raises(mirror.FeishuError, match='duplicate bug id'):
        mirror.sync(db, api)
    assert len(api.rows) == 2 and mirror.status(db)['pending'] == 1
    db.close()


def test_empty_production_base_returns_null_items():
    import bug_feishu
    from unittest.mock import patch
    client = bug_feishu.Client('base', 'table')
    with patch.object(client, 'api', return_value={'data': {'items': None, 'has_more': False}}):
        assert list(client.records()) == []
