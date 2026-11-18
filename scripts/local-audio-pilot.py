import argparse,json,os,resource,subprocess,tempfile,time
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--engine',choices=['small','large-v3-turbo','parakeet'],required=True);a=p.parse_args()
recording='1/2f233ed7-4127-41ca-bfe5-3e09a35cb666.mp3'
source=Path('/data/audio')/recording
out=Path('/output/new-lesson-pilot');out.mkdir(exist_ok=True)
dest=out/(a.engine+'.json')
if dest.exists():print('CACHED',dest,flush=True);raise SystemExit(0)
started=time.monotonic();rows=[];print('LOADING',a.engine,flush=True)
with tempfile.TemporaryDirectory() as td:
 wav=str(Path(td)/'pilot.wav')
 subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(source),'-t','120','-ac','1','-ar','16000',wav],check=True)
 if a.engine=='parakeet':
  import onnx_asr
  model=onnx_asr.load_model('nemo-parakeet-tdt-0.6b-v3','/cache/parakeet-v3',providers=['CPUExecutionProvider'])
  loading=time.monotonic()-started
  for offset in range(0,120,30):
   chunk=str(Path(td)/'chunk.wav')
   subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-ss',str(offset),'-i',wav,'-t','30',chunk],check=True)
   text=model.recognize(chunk)
   if not isinstance(text,str):raise TypeError('Unexpected transcript')
   rows.append({'start':offset,'end':offset+30,'text':text})
   print('PROGRESS',offset+30,'/120',flush=True)
  language=None;timing='Fixed 30-second chunk boundaries, not speech or word timestamps'
 else:
  from faster_whisper import WhisperModel
  model=WhisperModel(a.engine,device='cpu',compute_type='int8',cpu_threads=2,num_workers=1,download_root='/cache/whisper')
  loading=time.monotonic()-started
  segments,info=model.transcribe(wav,beam_size=5,temperature=0,condition_on_previous_text=False,vad_filter=True,word_timestamps=True)
  language=info.language;timing='Model-native estimated word timestamps'
  for s in segments:
   flags=[]
   if s.avg_logprob < -1:flags.append('low_log_probability')
   if s.no_speech_prob > .6:flags.append('high_no_speech_probability')
   if s.compression_ratio > 2.4:flags.append('repetition_signal')
   rows.append({'start':s.start,'end':s.end,'text':s.text,'words':[{'start':w.start,'end':w.end,'word':w.word,'probability':w.probability} for w in s.words or []],'review_flags':flags,'avg_logprob':s.avg_logprob,'no_speech_prob':s.no_speech_prob})
   print('PROGRESS',round(s.end,1),'/120',flush=True)
report={'schema_version':1,'recording':recording,'model':a.engine,'display_model':{'small':'Whisper small — 2 min','large-v3-turbo':'Whisper large-v3-turbo — 2 min','parakeet':'Parakeet v3 — 2 min'}[a.engine],'excerpt_start_seconds':0,'audio_seconds':120,'language':language,'segments':rows,'speaker_turns':[],'diarization_available':False,'word_alignment_available':a.engine!='parakeet','word_timing_method':timing,'warnings':['Unverified draft. No human reference transcript. No LLM rewriting.',timing,'Confidence signals do not guarantee accuracy.'],'benchmark':{'elapsed_seconds':round(time.monotonic()-started,2),'model_loading_seconds':round(loading,2),'audio_seconds':120,'peak_memory_mb':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024}}
tmp=dest.with_suffix('.part');tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2));os.chmod(tmp,0o600);os.chown(tmp,int(os.environ['ASR_UID']),int(os.environ['ASR_GID']));tmp.replace(dest)
print('DONE',a.engine,json.dumps(report['benchmark']),flush=True)
