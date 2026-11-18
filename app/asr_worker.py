"""One CPU worker. Database leases fence old attempts after interruption."""
import logging, os, subprocess, tempfile, threading, time
from pathlib import Path
from uuid import uuid4
from psycopg.types.json import Jsonb
from app.asr_queue import connection, source_path, MODEL, LABEL
log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
_model = None

class Superseded(Exception): pass

def update(job, phase, progress=None):
    with connection() as c:
        row=c.execute("UPDATE transcription_jobs SET phase=%s,progress=COALESCE(%s,progress),updated_at=now() WHERE id=%s AND run_token=%s AND status='running' RETURNING id", (phase,progress,job['id'],job['run_token'])).fetchone()
    if not row: raise Superseded()

def heartbeat(job, stop):
    while not stop.wait(15):
        try:
            with connection() as c:
                c.execute("UPDATE transcription_jobs SET updated_at=now() WHERE id=%s AND run_token=%s AND status='running'", (job['id'],job['run_token']))
        except Exception: log.warning('Heartbeat unavailable')

def claim():
    with connection() as c:
        c.execute("""UPDATE transcription_jobs SET status=CASE WHEN attempts>=3 THEN 'failed' ELSE 'queued' END,
            phase=CASE WHEN attempts>=3 THEN 'Обработка прервана. Можно повторить.' ELSE 'Повтор после прерывания' END,
            error=CASE WHEN attempts>=3 THEN 'Не удалось завершить после трёх попыток.' ELSE '' END,
            run_token=NULL,progress=0,updated_at=now() WHERE status='running' AND updated_at < now()-interval '3 minutes'""")
        row=c.execute("SELECT id FROM transcription_jobs WHERE status='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1").fetchone()
        if not row: return None
        return c.execute("UPDATE transcription_jobs SET status='running',attempts=attempts+1,run_token=%s,phase='Подготовка аудио',progress=0,updated_at=now() WHERE id=%s RETURNING *", (uuid4(),row['id'])).fetchone()

def process(job):
    global _model
    stop=threading.Event(); pulse=threading.Thread(target=heartbeat,args=(job,stop),daemon=True);pulse.start()
    try:
        with connection() as c:
            r=c.execute('SELECT * FROM audio_recordings WHERE id=%s', (job['recording_id'],)).fetchone()
        if not r: raise Superseded()
        source=source_path(r); st=source.stat()
        if (st.st_size,st.st_mtime_ns)!=(job['source_size'],job['source_mtime']): raise ValueError('source_changed')
        duration=r['trim_duration'] or r['duration_seconds']; rows=[]
        with tempfile.TemporaryDirectory() as td:
            wav=Path(td)/'lesson.wav'
            subprocess.run(['ffmpeg','-nostdin','-v','error','-threads','1','-protocol_whitelist','file,pipe','-i',str(source),'-map','0:a:0','-ac','1','-ar','16000','-c:a','pcm_s16le',str(wav)],check=True,timeout=180)
            update(job,'Загрузка модели',0)
            if _model is None:
                from faster_whisper import WhisperModel
                _model=WhisperModel(MODEL,device='cpu',compute_type='int8',cpu_threads=2,num_workers=1,download_root='/cache/whisper',local_files_only=True)
            update(job,'Распознавание',0)
            segments,info=_model.transcribe(str(wav),beam_size=5,temperature=0.0,condition_on_previous_text=False,vad_filter=True,word_timestamps=True)
            for s in segments:
                text=s.text.strip()
                if text:
                    flags=[]
                    if s.avg_logprob < -1: flags.append('low_log_probability')
                    if s.no_speech_prob > .6: flags.append('high_no_speech_probability')
                    if s.compression_ratio > 2.4: flags.append('repetition_signal')
                    rows.append({'start':float(s.start),'end':float(s.end),'text':text,'review_flags':flags,
                                 'words':[{'start':float(w.start),'end':float(w.end),'word':w.word,'probability':float(w.probability)} for w in s.words or []]})
                update(job,'Распознавание',min(99,int(s.end/max(duration,1)*100)))
        update(job,'Сохранение черновика',99)
        payload={'segments':rows,'audio_seconds':duration,'excerpt_start_seconds':0,'draft':True,'language':info.language,
                 'diarization_available':False,'warnings':['Непроверенный текст. Метки говорящих пока отсутствуют.','Автоматические сигналы не гарантируют отсутствие ошибок.']}
        with connection() as c:
            current=c.execute('SELECT * FROM audio_recordings WHERE id=%s FOR UPDATE',(r['id'],)).fetchone()
            j=c.execute('SELECT * FROM transcription_jobs WHERE id=%s FOR UPDATE',(job['id'],)).fetchone()
            if not current or not j or j['status']!='running' or j['run_token']!=job['run_token']: raise Superseded()
            now=source_path(current).stat()
            if (now.st_size,now.st_mtime_ns)!=(job['source_size'],job['source_mtime']):raise ValueError('source_changed')
            transcript=c.execute('INSERT INTO recording_transcripts(recording_id,model,payload,source_size,source_mtime) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(recording_id,model) DO UPDATE SET payload=excluded.payload,source_size=excluded.source_size,source_mtime=excluded.source_mtime,created_at=now() RETURNING id', (r['id'],LABEL,Jsonb(payload),job['source_size'],job['source_mtime'])).fetchone()
            c.execute("UPDATE transcription_jobs SET status='done',phase=%s,progress=100,transcript_id=%s,updated_at=now() WHERE id=%s", ('Черновик готов' if rows else 'Готово: речь не обнаружена',transcript['id'],job['id']))
        log.info('Completed job %s, %s segments',job['id'],len(rows))
    except Superseded: log.info('Attempt superseded or cancelled: %s',job['id'])
    except Exception as exc:
        log.exception('Job %s failed: %s',job['id'],type(exc).__name__)
        with connection() as c:
            c.execute("UPDATE transcription_jobs SET status='failed',phase='Не удалось распознать запись',error=%s,updated_at=now() WHERE id=%s AND run_token=%s AND status='running'", ('Запись изменилась. Запустите распознавание заново.' if str(exc)=='source_changed' else 'Обработка прервана. Можно повторить запуск.',job['id'],job['run_token']))
    finally:stop.set();pulse.join(timeout=5)

def main():
    # Session lock ensures one worker even if compose is accidentally scaled.
    while True:
        try:
            with connection() as lock:
                if not lock.execute('SELECT pg_try_advisory_lock(78144501) AS ok').fetchone()['ok']:
                    time.sleep(5);continue
                lock.commit()
                while True:
                    lock.execute('SELECT 1')
                    lock.commit()
                    job=claim()
                    if job:process(job)
                    else:time.sleep(3)
        except Exception as exc:
            log.error('Worker reconnecting: %s',type(exc).__name__);time.sleep(5)
if __name__=='__main__':main()
