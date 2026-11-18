"""One bounded, explicit ASR request; never automatically retry a paid call."""
import argparse, hashlib, json, os, subprocess, time
from pathlib import Path
import httpx
p=argparse.ArgumentParser()
p.add_argument('--audio',required=True)
p.add_argument('--output',required=True)
p.add_argument('--start',type=float,default=0)
p.add_argument('--seconds',type=float,default=120)
args=p.parse_args()
if not 0<args.seconds<=120 or args.start<0: p.error('Pilot limited to 120 seconds')
audio=Path(args.audio)
if not audio.is_file():p.error('Audio does not exist')
out=Path(args.output);out.mkdir(parents=True,exist_ok=True)
result=out/'openai-diarized.json';sent=out/'openai-request-sent'
if result.exists():print('CACHED_RESULT',result);raise SystemExit(0)
if sent.exists():p.error('Request already attempted; no automatic paid retry')
clip=out/'pilot.wav'
subprocess.run(['ffmpeg','-nostdin','-y','-v','error','-ss',str(args.start),'-i',str(audio),'-t',str(args.seconds),'-ac','1','-ar','16000','-c:a','pcm_s16le',str(clip)],check=True)
if clip.stat().st_size>25_000_000:p.error('Clip exceeds API limit')
key=os.environ.get('OPENAI_API_KEY','').strip()
if not key:p.error('Missing server API key')
with sent.open('x') as f:f.write(time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()))
t=time.monotonic()
with clip.open('rb') as f:
 try:
  r=httpx.post('https://api.openai.com/v1/audio/transcriptions',
      headers={'Authorization':'Bearer '+key},
      data={'model':'gpt-4o-transcribe-diarize','response_format':'diarized_json','chunking_strategy':'auto'},
      files={'file':('pilot.wav',f,'audio/wav')},timeout=600)
 except httpx.HTTPError as e:
  print('API_NETWORK_ERROR',type(e).__name__,'No automatic retry');raise SystemExit(1)
if r.status_code!=200:
 try:err=r.json().get('error') or {}
 except ValueError:err={}
 print('API_ERROR',r.status_code,err.get('type'),err.get('code'))
 raise SystemExit(1)
data=r.json()
segments=data.get('segments')
if not isinstance(segments,list) or not segments:
 (out/'openai-invalid-response.json').write_text(json.dumps(data,ensure_ascii=False))
 raise SystemExit('No segments in API response')
for seg in segments:
 if not all(k in seg for k in ['start','end','text','speaker']):raise SystemExit('Invalid speaker segment')
data['_pilot']={'model':'gpt-4o-transcribe-diarize','start':args.start,'seconds':args.seconds,
                'elapsed_seconds':round(time.monotonic()-t,2),'clip_sha256':hashlib.sha256(clip.read_bytes()).hexdigest()}
result.write_text(json.dumps(data,ensure_ascii=False,indent=2))
def stamp(t):return f'{int(t)//60:02}:{int(t)%60:02}'
text='\n'.join(f'[{stamp(s["start"]+args.start)}–{stamp(s["end"]+args.start)}] {s["speaker"]}: {s["text"]}' for s in segments)
(out/'openai-diarized.txt').write_text(text+'\n')
print('API_OK',len(segments),'segments',len(set(s['speaker'] for s in segments)),'speakers',data['_pilot']['elapsed_seconds'],'seconds', 'usage',data.get('usage'))
