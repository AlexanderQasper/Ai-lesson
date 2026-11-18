"""Durable, private CPU transcription queue; no external inference API."""
import os
from pathlib import Path
from uuid import UUID, uuid4
import psycopg
from psycopg.rows import dict_row
from fastapi import Form, HTTPException, Request

MODEL = 'large-v3-turbo'
LABEL = 'Whisper large-v3-turbo — полный урок'
ACTIVE = ('queued', 'running')

def connection():
    return psycopg.connect(host='postgres', dbname='lessonai', user='lessonai',
                          password=os.environ['POSTGRES_PASSWORD'], connect_timeout=5,
                          row_factory=dict_row)

def initialize():
    with connection() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS transcription_jobs (
            id UUID PRIMARY KEY, recording_id UUID NOT NULL REFERENCES audio_recordings(id) ON DELETE CASCADE,
            source_size BIGINT NOT NULL, source_mtime BIGINT NOT NULL, model TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','done','failed','cancelled')),
            progress INT NOT NULL DEFAULT 0, phase TEXT NOT NULL DEFAULT 'В очереди', error TEXT NOT NULL DEFAULT '',
            attempts INT NOT NULL DEFAULT 0, run_token UUID, transcript_id BIGINT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE(recording_id,source_size,source_mtime,model))""")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS transcription_one_active ON transcription_jobs(recording_id) WHERE status IN ('queued','running')")

def assert_editable(c, identifier):
    if c.execute("SELECT 1 FROM transcription_jobs WHERE recording_id=%s AND status IN ('queued','running')", (identifier,)).fetchone():
        raise HTTPException(409, 'Сначала отмените распознавание или дождитесь его завершения, затем изменяйте запись.')

def source_path(row):
    root = Path(os.environ.get('MATERIALS_DIR', '/data')) / 'audio'
    return root / str(row['user_id']) / (str(row['id']) + ('.trim.mp3' if row['trim_size'] else '.mp3'))

def public(row):
    if not row: return {'status': 'idle', 'progress': 0, 'phase': 'Локальное распознавание полного урока. Без оплаты API.'}
    return {k: str(row[k]) if k == 'id' else row[k] for k in ('id','status','progress','phase','error','transcript_id')}

def install(app):
    from app.teacher import auth
    @app.post('/recordings/{identifier}/transcribe')
    def start(identifier: UUID, request: Request, csrf: str = Form(...)):
        u = auth(request, csrf)
        with connection() as c:
            r = c.execute('SELECT * FROM audio_recordings WHERE id=%s AND user_id=%s FOR UPDATE', (identifier,u['id'])).fetchone()
            if not r: raise HTTPException(404, 'Запись не найдена')
            if not 1 <= r['duration_seconds'] <= 7200: raise HTTPException(400, 'Распознавание доступно для записей до двух часов.')
            p = source_path(r)
            if not p.is_file(): raise HTTPException(404, 'Аудиофайл не найден')
            st = p.stat()
            active = c.execute("SELECT * FROM transcription_jobs WHERE recording_id=%s AND status IN ('queued','running')", (identifier,)).fetchone()
            if active: return public(active)
            row = c.execute('SELECT * FROM transcription_jobs WHERE recording_id=%s AND source_size=%s AND source_mtime=%s AND model=%s', (identifier,st.st_size,st.st_mtime_ns,MODEL)).fetchone()
            if row and row['status'] == 'done': return public(row)
            if row:
                row = c.execute("UPDATE transcription_jobs SET status='queued',progress=0,phase='В очереди',error='',attempts=0,run_token=NULL,updated_at=now() WHERE id=%s RETURNING *", (row['id'],)).fetchone()
            else:
                row = c.execute('INSERT INTO transcription_jobs(id,recording_id,source_size,source_mtime,model) VALUES(%s,%s,%s,%s,%s) RETURNING *', (uuid4(),identifier,st.st_size,st.st_mtime_ns,MODEL)).fetchone()
        return public(row)
    @app.get('/recordings/{identifier}/transcription-status')
    def status(identifier: UUID, request: Request):
        u = auth(request)
        with connection() as c:
            r = c.execute('SELECT * FROM audio_recordings WHERE id=%s AND user_id=%s', (identifier,u['id'])).fetchone()
            if not r: raise HTTPException(404, 'Запись не найдена')
            p = source_path(r)
            if not p.is_file(): raise HTTPException(404, 'Аудиофайл не найден')
            st = p.stat()
            row = c.execute('SELECT * FROM transcription_jobs WHERE recording_id=%s AND source_size=%s AND source_mtime=%s AND model=%s', (identifier,st.st_size,st.st_mtime_ns,MODEL)).fetchone()
        return public(row)
    @app.post('/recordings/{identifier}/transcription-cancel')
    def cancel(identifier: UUID, request: Request, csrf: str = Form(...)):
        u = auth(request,csrf)
        with connection() as c:
            if not c.execute('SELECT id FROM audio_recordings WHERE id=%s AND user_id=%s FOR UPDATE', (identifier,u['id'])).fetchone(): raise HTTPException(404)
            row = c.execute("UPDATE transcription_jobs SET status='cancelled',phase='Отменено',updated_at=now() WHERE recording_id=%s AND status IN ('queued','running') RETURNING *", (identifier,)).fetchone()
        return public(row)
