"""Authenticated queue integration checks, with isolated disposable fixtures."""
import os,secrets,subprocess,tempfile
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app,db,COOKIE,digest
from app.uploads import ROOT
from app import asr_worker
from app.asr_queue import MODEL

identifier=uuid4();token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(32);uid=None
class Word:
    start=0.;end=1.;word='test';probability=.5
class Segment:
    start=0.;end=1.;text='test';avg_logprob=-.2;no_speech_prob=.1;compression_ratio=1.;words=[Word()]
class FakeModel:
    def transcribe(self,*args,**kwargs):
        from types import SimpleNamespace
        return iter([Segment()]),SimpleNamespace(language='en')
try:
    with TestClient(app,base_url='https://projector-school.info') as client:
        with db() as c:
            uid=c.execute("INSERT INTO users(google_sub,email,name) VALUES(%s,'queue-test@example.invalid','Queue test') RETURNING id",('queue-test-'+str(identifier),)).fetchone()['id']
            c.execute("INSERT INTO sessions(token_hash,user_id,csrf,expires_at) VALUES(%s,%s,%s,now()+interval '1 hour')",(digest(token),uid,csrf))
            folder=ROOT/str(uid);folder.mkdir(mode=0o700);source=folder/(str(identifier)+'.mp3')
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','anullsrc=r=16000:cl=mono','-t','2','-c:a','libmp3lame',str(source)],check=True)
            source.chmod(0o600)
            c.execute('INSERT INTO audio_recordings(id,user_id,title,original_name,size_bytes,duration_seconds) VALUES(%s,%s,%s,%s,%s,2)',(identifier,uid,'Queue test','test.mp3',source.stat().st_size))
        prefix='/recordings/'+str(identifier)
        assert client.get(prefix+'/transcription-status').status_code==401
        client.cookies.set(COOKIE,token,domain='projector-school.info',path='/')
        assert client.post(prefix+'/transcribe',data={'csrf':'bad'}).status_code==403
        assert client.post('/recordings/'+str(uuid4())+'/transcribe',data={'csrf':csrf}).status_code==404
        a=client.post(prefix+'/transcribe',data={'csrf':csrf});assert a.status_code==200,a.text
        b=client.post(prefix+'/transcribe',data={'csrf':csrf});assert a.json()['id']==b.json()['id']
        assert client.post(prefix+'/trim',data={'csrf':csrf,'start':'0','end':'1'}).status_code==409
        assert client.post(prefix+'/delete',data={'csrf':csrf}).status_code==409
        assert client.post(prefix+'/transcription-cancel',data={'csrf':csrf}).json()['status']=='cancelled'
        assert client.post(prefix+'/transcribe',data={'csrf':csrf}).json()['id']==a.json()['id']
        with db() as c:
            job=c.execute("UPDATE transcription_jobs SET status='running',run_token=%s,updated_at=now() WHERE id=%s RETURNING *",(uuid4(),a.json()['id'])).fetchone()
        with patch.object(asr_worker,'_model',FakeModel()):asr_worker.process(job)
        done=client.get(prefix+'/transcription-status').json();assert done['status']=='done',done
        assert client.post(prefix+'/transcribe',data={'csrf':csrf}).json()['status']=='done'
        assert 'test' in client.get(prefix+'/transcript').text
        # A changed source must never receive an old attempt's result.
        with db() as c:
            job=c.execute("UPDATE transcription_jobs SET status='running',run_token=%s,updated_at=now() WHERE id=%s RETURNING *",(uuid4(),a.json()['id'])).fetchone()
        source.write_bytes(source.read_bytes()+b'changed')
        with patch.object(asr_worker,'_model',FakeModel()):asr_worker.process(job)
        with db() as c:assert c.execute('SELECT status FROM transcription_jobs WHERE id=%s',(job['id'],)).fetchone()['status']=='failed'
        # No partial completion from a cancelled/old lease.
        try:asr_worker.update(job,'stale',50);raise AssertionError('Lease accepted')
        except asr_worker.Superseded:pass
        print('PASS queue: auth, CSRF, duplicate launch, edit/delete lock, cancellation, retry, result, cache reuse, source version, lease fencing')
finally:
    if uid:
        with db() as c:c.execute('DELETE FROM users WHERE id=%s',(uid,))
        import shutil
        shutil.rmtree(ROOT/str(uid))
