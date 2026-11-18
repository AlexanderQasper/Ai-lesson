from pathlib import Path
import shutil,datetime
root=Path('/home/deploy/lesson-ai');backup=Path('/tmp')/('queue-backup-'+datetime.datetime.now().strftime('%Y%m%d%H%M%S'));backup.mkdir()
for name in ['app/main.py','app/trimming.py','app/templates/site.html','app/templates/teacher.html']:
 p=root/name;shutil.copy2(p,backup/p.name)
p=root/'app/main.py';s=p.read_text()
needle='    initialize_teacher()\n'
if 'initialize_asr_queue' not in s:
 assert needle in s;s=s.replace(needle,needle+'    from app.asr_queue import initialize as initialize_asr_queue\n    initialize_asr_queue()\n',1)
if 'install_asr_queue' not in s:s+='\nfrom app.asr_queue import install as install_asr_queue\ninstall_asr_queue(app)\n'
p.write_text(s)
p=root/'app/trimming.py';s=p.read_text()
block='                from app.asr_queue import assert_editable\n                assert_editable(conn,identifier)\n'
s=s.replace(block,'')
needle='                if not row: raise HTTPException(404,"Recording not found")'
s=s.replace(needle,needle+'\n'+block.rstrip(),2)
p.write_text(s)
p=root/'app/templates/site.html';s=p.read_text();needle='<div class="recording-tools">'
if "include 'asr-controls.html'" not in s:
 assert needle in s;s=s.replace(needle,needle+"{% include 'asr-controls.html' %}",1)
if 'src="/assets/editor/asr.js"' not in s:s=s.replace('</body>','<script src="/assets/editor/asr.js" defer></script></body>')
p.write_text(s)
p=root/'app/templates/teacher.html';s=p.read_text().replace('Тестовое распознавание фрагмента записи. Длительность указана у каждого черновика.','Черновики распознавания. Длительность указана у каждого результата.').replace('Первые {{t.duration|int}} секунд · черновик','Распознано {{t.duration|int}} секунд · черновик')
p.write_text(s)
import py_compile
for name in ['main','trimming','asr_queue','asr_worker']:py_compile.compile(str(root/'app'/(name+'.py')),doraise=True)
print('QUEUE_INSTALLED',backup)
