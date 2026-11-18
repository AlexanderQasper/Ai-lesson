"""Real offline worker smoke; disposable fixture, original lesson unchanged."""
import secrets,subprocess,time,shutil
from uuid import uuid4
from fastapi.testclient import TestClient
from app.main import app,db,COOKIE,digest
from app.uploads import ROOT
from app.asr_queue import source_path
identifier=uuid4();uid=None;token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(32)
try:
 with TestClient(app,base_url='https://projector-school.info') as client:
  with db() as c:
   original=c.execute('SELECT * FROM audio_recordings WHERE id=%s',('2f233ed7-4127-41ca-bfe5-3e09a35cb666',)).fetchone()
   uid=c.execute("INSERT INTO users(google_sub,email,name) VALUES(%s,'smoke@example.invalid','Queue smoke') RETURNING id",('smoke-'+str(identifier),)).fetchone()['id']
   c.execute("INSERT INTO sessions(token_hash,user_id,csrf,expires_at) VALUES(%s,%s,%s,now()+interval '1 hour')",(digest(token),uid,csrf))
   folder=ROOT/str(uid);folder.mkdir(mode=0o700);source=folder/(str(identifier)+'.mp3')
   subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(source_path(original)),'-t','12','-c:a','libmp3lame',str(source)],check=True);source.chmod(0o600)
   c.execute('INSERT INTO audio_recordings(id,user_id,title,original_name,size_bytes,duration_seconds) VALUES(%s,%s,%s,%s,%s,12)',(identifier,uid,'Queue smoke','smoke.mp3',source.stat().st_size))
  client.cookies.set(COOKIE,token,domain='projector-school.info',path='/')
  prefix='/recordings/'+str(identifier)
  a=client.post(prefix+'/transcribe',data={'csrf':csrf});assert a.status_code==200,a.text
  for i in range(90):
   status=client.get(prefix+'/transcription-status').json()
   if i%6==0 or status['status'] in ('done','failed'):print('SMOKE',status['status'],status['phase'],status['progress'],flush=True)
   if status['status']=='failed':raise RuntimeError(status['error'])
   if status['status']=='done':
    with db() as c:
     t=c.execute('SELECT payload FROM recording_transcripts WHERE id=%s',(status['transcript_id'],)).fetchone()['payload']
    assert t['segments'],'No speech recognized'
    assert client.get(prefix+'/transcript').status_code==200
    print('PASS REAL WORKER',len(t['segments']),'segments; language',t['language'],flush=True);break
   time.sleep(3)
  else:raise TimeoutError('Worker did not finish in 270 seconds')
finally:
 if uid:
  with db() as c:c.execute('DELETE FROM users WHERE id=%s',(uid,))
  shutil.rmtree(ROOT/str(uid))
