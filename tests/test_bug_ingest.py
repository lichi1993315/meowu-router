import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import bug_ingest as ingest
import bug_store as store


V1 = 'unity-taptap-3.1.24.26.11.29.f4253bd36'
V2 = V1.replace('3.1.24','3.1.25')
STEAM = V1.replace('taptap','steam')


def manifest(version=V1):
    def row(v):
        return dict(version=v, confirmed=True, checked_at=store.now(), evidence='test receipt')
    return dict(taptap=row(version), steam_playtest=row(STEAM))


def record(rid, player='p1', version=V1, method='Take', resource='seed', received=1):
    time = f'2026-11-29T06:00:{received:02d}.123000Z'
    msg = f'KeyError: key={resource} token=sk-supersensitiveapikey'
    stack = f'GamePlay.Farm.Work.{method} (System.String key) (at Farm.cs:{received})'
    return dict(headers={'x-client-version': version.removeprefix('unity-'), 'x-user-id':player},
                payload=dict(report_id=rid,timestamp=time,reason='unity_exception',session_id='s1',
                             message='run=id phase=harvest count=5\n'+msg+'\n'+stack,phase='harvest',
                             error_message=msg,stack_trace=stack),
                received_at=time)


def setup(tmp):
    db = store.connect(tmp/'board.sqlite')
    logs = tmp/'logs'
    logs.mkdir()
    releases = tmp/'releases.json'
    releases.write_text(json.dumps(manifest()))
    return db,logs,releases


def diagnostic(logs, records):
    with sqlite3.connect(logs/'diagnostic_reports.sqlite3') as src:
        src.execute('CREATE TABLE IF NOT EXISTS reports (id TEXT PRIMARY KEY,body TEXT,received REAL)')
        for idx, row in enumerate(records):
            src.execute('INSERT INTO reports VALUES (?,?,?)',(row['payload']['report_id'],json.dumps(row),idx+1))


def legacy(record):
    return dict(body=record['payload'],headers=record['headers'],timestamp=record['received_at'])


def test_group_retry_sources_counts_and_release_switch(tmp_path):
    db,logs,release = setup(tmp_path)
    a,b,c,d = record('a'),record('b',version=STEAM,received=2),record('c',player='',received=3),record('d',method='Save')
    diagnostic(logs,[a,b,c,d])
    file = logs/'a.jsonl'
    before = record('future',version=V2)
    file.write_text('\n'.join(json.dumps(legacy(r)) for r in (a,before,record('other',resource='fish'))))
    assert ingest.run(db,logs,release)['status']=='ok'
    assert ingest.run(db,logs,release)['added']==0
    rows = store.list_bugs(db)
    assert len(rows)==3
    group = next(r for r in rows if r['reports']==3)
    assert (group['players'],group['sessions'],group['anonymous'])==(1,2,1)
    assert (store.list_bugs(db,channel='steam_playtest',id=group['id'])[0]['reports'])==1
    samples=store.get_bug(db,group['id'])['samples']
    assert all('supersensitive' not in s['message'] for s in samples)
    assert all(s['context']['reported_count']==5 for s in samples)
    assert len(store.list_bugs(db,session='s1'))==3
    release.write_text(json.dumps(manifest(V2)))
    assert ingest.run(db,logs,release)['added']==1
    assert sum(r['reports'] for r in store.list_bugs(db,latest=True))==2
    assert sum(r['reports'] for r in store.list_bugs(db))==6


def test_claim_merge_split_regression(tmp_path):
    db,logs,rel=setup(tmp_path)
    rec=record('a')
    diagnostic(logs,[rec,record('b',method='Save'),record('c',received=3)])
    ingest.run(db,logs,rel)
    a,b=store.list_bugs(db)
    def action(ident,kind,**data):
        return store.update_bug(db,ident,kind,'reviewer',revision=store.get_bug(db,ident)['revision'],**data)
    main = a['id']
    action(main,'transition',status='待修复',reason='复现收菜失败')
    stale = store.get_bug(db,main)['revision']
    action(main,'transition',status='修复中',owner='worker')
    with pytest.raises(ValueError):
        store.update_bug(db,main,'transition','other',revision=stale,status='修复中',owner='other')
    with pytest.raises(ValueError):
        action(main,'transition',status='已修复')
    action(main,'transition',status='待验收',branch='fix/farm',commit_sha='abcdef123',evidence='正式入口复现及重进通过')
    action(main,'transition',status='已修复')
    action(main,'published',version=V2,reason='包归档包含提交')
    action(b['id'],'merge',target=main,reason='同一根因')
    assert store.get_bug(db,b['id'])['merged_into']==main
    action(main,'split',sample=store.get_bug(db,main)['samples'][0]['key'],reason='分支结果不同')
    old=record('old',method='Save',received=8)
    # Use the original signature to check old build continuation versus verified fixed version.
    old['payload']['message']=rec['payload']['message']
    old['payload']['stack_trace']=rec['payload']['stack_trace']
    diagnostic(logs,[old])
    ingest.run(db,logs,rel)
    assert store.get_bug(db,main)['status']=='已修复'
    new=record('new',version=V2,received=9)
    new['payload']['stack_trace']=old['payload']['stack_trace']
    rel.write_text(json.dumps(manifest(V2)))
    diagnostic(logs,[new])
    ingest.run(db,logs,rel)
    assert store.get_bug(db,main)['status']=='待研判'


def test_partial_failure_retry_and_expired_manifest(tmp_path):
    db,logs,rel=setup(tmp_path)
    f=logs/'one.jsonl'
    a=json.dumps(legacy(record('a')))
    f.write_text(a+'\n{')
    assert ingest.run(db,logs,rel)['status']=='error'
    assert not store.list_bugs(db)
    f.write_text(a)
    assert ingest.run(db,logs,rel)['added']==1
    assert ingest.run(db,logs,rel)['added']==0
    data=manifest()
    data['taptap']['checked_at']=(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()
    rel.write_text(json.dumps(data))
    ingest.run(db,logs,rel)
    row=next(r for r in store.health(db)['releases'] if r['channel']=='taptap')
    assert not row['confirmed'] and row['version']==V1
    assert '已过期' in row['evidence']


def test_recovery_matches_original_without_double_count(tmp_path):
    db,logs,rel=setup(tmp_path)
    recovered=tmp_path/'recovery'
    recovered.mkdir()
    a=record('original')
    notice=legacy(a)
    notice['body']=dict(notice['body'])
    del notice['body']['report_id'], notice['body']['error_message'], notice['body']['stack_trace']
    (recovered/'one.jsonl').write_text(json.dumps(notice))
    assert ingest.run(db,logs,rel,recovered)['added']==1
    diagnostic(logs,[a])
    ingest.run(db,logs,rel,recovered)
    bug=store.list_bugs(db)[0]
    assert bug['reports']==1 and store.get_bug(db,bug['id'])['samples'][0]['source']=='diagnostic'
    assert ingest.run(db,logs,rel,recovered)['added']==0


def test_corrupt_diagnostic_does_not_starve_later_rows_and_fix_retries(tmp_path):
    db,logs,rel=setup(tmp_path)
    diagnostic(logs,[record('bad'),record('good')])
    p=logs/'diagnostic_reports.sqlite3'
    with sqlite3.connect(p) as src:
        src.execute("UPDATE reports SET body='{' WHERE id='bad'")
    assert ingest.run(db,logs,rel)['status']=='error'
    assert sum(b['reports'] for b in store.list_bugs(db))==1
    with sqlite3.connect(p) as src:
        src.execute("UPDATE reports SET body=? WHERE id='bad'",(json.dumps(record('bad')),))
    assert ingest.run(db,logs,rel)['status']=='ok'
    assert sum(b['reports'] for b in store.list_bugs(db))==2


def test_addressable_key_without_stack_and_lock(tmp_path):
    import fcntl
    db,logs,rel=setup(tmp_path)
    entries = [record('a'),record('b',received=2),record('c',received=3)]
    for i,row in enumerate(entries):
        p=row['payload']
        p['message']=p['error_message']='InvalidKeyException: Key=Assets/Bundle/UI/'+('map' if i<2 else 'sea')+'.png'
        p['stack_trace']=''
    diagnostic(logs,entries)
    with open(str(tmp_path/'board.sqlite')+'.ingest.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        assert ingest.run(db,logs,rel)['status']=='busy'
        assert not store.list_bugs(db)
    assert ingest.run(db,logs,rel)['status']=='ok'
    assert sorted(b['reports'] for b in store.list_bugs(db))==[1,2]


def test_clipped_vendor_diagnostics_remove_wire_payload_and_keep_operation(tmp_path):
    db,logs,rel=setup(tmp_path)
    rows=[record(str(i),received=i) for i in range(1,5)]
    for i,r in enumerate(rows):
        p=r['payload']
        del p['stack_trace'],p['error_message']
        if i%2:
            m=json.dumps({'tid':i,'div':'HTTP2ContentConsumer','ex':[{'msg':"Ping ACK isn't received in time!",
               'stack':'  at Best.HTTP.Consumer.Run () [0x0072e] in /Packages/HTTP2.cs:381'}]},separators=(',',':'))
            p['message']=m[:-1]+',"more":"clipped'
        else:
            p['message']='{"tid":'+str(i)+',"div":"HTTP2Stream","msg":"['+str(i)+'] ProcessIncomingFrames - Header Frames: [payload=PRIVATE_BYTES'
    diagnostic(logs,rows)
    ingest.run(db,logs,rel)
    groups=store.list_bugs(db)
    assert [(g['module'], g['reports']) for g in groups] == [('HTTP2Stream', 2)]
    for group in groups:
        assert 'PRIVATE_BYTES' not in json.dumps(store.get_bug(db,group['id']))

def test_historical_ping_ack_excluded_from_board_and_counts(tmp_path):
    db, logs, releases = setup(tmp_path)
    item = ingest.prepare(record('old'), 'diagnostic', 'old', {ingest.version_key(V1): ('taptap', V1)})
    item['message'] = item['title'] = "HTTP2ContentConsumer: Ping ACK isn't received in time!"
    item['fingerprint'] = 'historical-ping-ack'
    with db:
        store.add_sample(db, item)
    diagnostic(logs, [record('other')])
    ingest.run(db, logs, releases)
    assert not store.get_bug(db, 'BUG-000001')
    assert len(store.list_bugs(db, latest=True)) == 1
    assert next(r for r in store.health(db)['releases'] if r['channel'] == 'taptap')['reports'] == 1


def test_other_http2_consumer_error_remains_actionable(tmp_path):
    db, logs, releases = setup(tmp_path)
    row = record('gzip')
    row['payload']['error_message'] = json.dumps(
        {'tid': 1, 'div': 'HTTP2ContentConsumer', 'ex': [{'msg': 'Bad GZIP header.'}]},
        separators=(',', ':'))
    diagnostic(logs, [row])
    assert ingest.run(db, logs, releases)['status'] == 'ok'
    assert [r['message'] for r in store.list_bugs(db)] == ['HTTP2ContentConsumer: Bad GZIP header.']
