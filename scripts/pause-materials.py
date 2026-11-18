from pathlib import Path
from datetime import datetime
import shutil
import subprocess
root=Path('/home/deploy/lesson-ai')
backup=Path('/tmp/materials-pause-'+datetime.now().strftime('%Y%m%d%H%M%S'))
backup.mkdir(mode=0o700)
for name in ['app/assistant.py','app/templates/site.html','app/templates/materials.html']:
 p=root/name; dest=backup/name; dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest)
p=root/'app/assistant.py';s=p.read_text()
needle='    install_methodist(app)\n'
assert needle in s
if 'materials_pause_gate' not in s:
 s=s.replace(needle,needle+'''    @app.middleware('http')
    async def materials_pause_gate(request,call_next):
        path=request.url.path
        if path.startswith('/teacher/'):
            if request.method not in ('GET','HEAD'):
                return JSONResponse({'detail':'Создание и проверка материалов временно отключены.'},status_code=503)
            readable=(path=='/teacher/materials' and not request.query_params.get('tab')) or (path.startswith('/teacher/materials/') and path.endswith('/download'))
            if not readable:
                u=current_user(request)
                if not u: return RedirectResponse('/login',303)
                return page(request,'materials-paused',user=u,page_title='Раздел на паузе')
        return await call_next(request)
''',1)
p.write_text(s)
p=root/'app/templates/site.html';s=p.read_text();needle="{% elif view=='workspace' %}"
assert needle in s
bad="{% elif view=='materials-paused' %}{% include 'materials-paused.html' %}"
title="{% elif view=='materials-paused' %}Раздел на паузе"
s=s.replace(bad,'').replace(title,'')
i=s.find(needle);assert i>0
s=s[:i]+title+s[i:]
i=s.rfind(needle);assert i>0
s=s[:i]+bad+s[i:]
p.write_text(s)
(root/'app/templates/materials-paused.html').write_text('''<section class="workspace"><h1>Материалы — на паузе</h1><p>Создание, загрузка и проверка материалов временно отключены. Сейчас работаем с аудиозаписями уроков.</p><p><a class="btn" href="/account">Перейти к записям уроков</a> <a class="download" href="/teacher/materials">Посмотреть сохранённые материалы</a></p></section>''')
p=root/'app/templates/materials.html';s=p.read_text()
s=s.replace('<a class="btn" href="/teacher/prepare">Добавить материал</a>','<p class="notice">Создание и проверка материалов временно отключены. Сохранённые материалы доступны для просмотра.</p>')
s=s.replace('<a class="download" href="/teacher/prepare?edit={{item.id}}">Редактировать</a>','')
p.write_text(s)
subprocess.run(['python3','-m','py_compile','app/assistant.py'],cwd=root,check=True)
print('PAUSE_READY',backup)
