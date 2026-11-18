import json,subprocess
from pathlib import Path
reports=[]
root=Path('asr-results/new-lesson-pilot')
for filename,label in [('small.json','Whisper small — 2 min'),('large-v3-turbo.json','Whisper large-v3-turbo — 2 min'),('parakeet.json','Parakeet v3 — 2 min'),('openai-diarized.json','OpenAI diarize — 2 min')]:
 r=json.loads((root/filename).read_text())
 reports.append({'model':label,'segments':r['segments'],'warnings':r.get('warnings',[])})
program="""
import json,sys
from uuid import UUID
from psycopg.types.json import Jsonb
from app.main import db
from app.uploads import ROOT
identifier=UUID('2f233ed7-4127-41ca-bfe5-3e09a35cb666');owner=1
with db() as c:
 row=c.execute('SELECT duration_seconds,trim_size FROM audio_recordings WHERE id=%s AND user_id=%s',(identifier,owner)).fetchone()
 if not row or row['duration_seconds']<120:raise ValueError('Recording ownership/duration mismatch')
 path=ROOT/str(owner)/(str(identifier)+('.trim.mp3' if row['trim_size'] else '.mp3'));stat=path.stat()
 for r in json.load(sys.stdin):
  payload={'segments':r['segments'],'audio_seconds':120,'excerpt_start_seconds':0,'draft':True,'warnings':r['warnings']}
  c.execute('INSERT INTO recording_transcripts(recording_id,model,payload,source_size,source_mtime) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(recording_id,model) DO UPDATE SET payload=excluded.payload,source_size=excluded.source_size,source_mtime=excluded.source_mtime',(identifier,r['model'],Jsonb(payload),stat.st_size,stat.st_mtime_ns))
  print('IMPORTED',r['model'],len(r['segments']))
"""
subprocess.run(['docker','compose','exec','-T','backend','python','-c',program],input=json.dumps(reports).encode(),check=True)
