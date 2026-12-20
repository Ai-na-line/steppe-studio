import sqlite3, threading, uuid, subprocess, sys, os, shutil, logging, tempfile, zipfile
from pathlib import Path
from contextlib import asynccontextmanager,contextmanager,closing
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
ROOT=Path(__file__).resolve().parent
tracks=['Quiet_Circuit','After_Hours','Velvet_Rain','Glass_Tide','Redline','Horizon','Amberlight','Amberlight_Air','Amberlight_Fire']

class Task(BaseModel):
    song:str
    seed:int=Field(default=25,ge=1,le=999999)
    variation:float=Field(default=.65,ge=0,le=1)

def render(folder,key,song,seed,variation):
    if shutil.disk_usage(folder).free<1200*1024**2:raise RuntimeError('Storage')
    with tempfile.TemporaryDirectory(dir=folder,prefix='work-') as tmp:
        d=Path(tmp)
        def run(script,*args):
            subprocess.run([sys.executable,str(ROOT/(script+'.py')),*map(str,args)],cwd=d,env=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1'),check=True,timeout=1200)
        i=tracks.index(song)
        if i<5:run('compose',i)
        elif i==5:run('horizon');run('orchestra')
        elif i==6:run('strings');run('acoustic')
        else:
            take=song.split('_')[1]
            run('arrange','--take',take,'--seed',seed,'--variation',variation)
            run('mix',take)
        mp3=d/(song+'.mp3')
        seconds=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',str(mp3)],timeout=30))
        if not 120<seconds<180:raise ValueError('Length')
        if i>=7:
            with zipfile.ZipFile(d/'parts.zip','w',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
                for part in ['Rhythm','Melody','Reply']:
                    f=d/f'{take}_{part}.wav'
                    z.write(f,f.name)
            (d/'parts.zip').replace(folder/(key+'.zip'))
        mp3.replace(folder/(key+'.mp3'))

def install(app,base):
    folder=base/'music'
    folder.mkdir(exist_ok=True,parents=True)
    @contextmanager
    def db():
        with closing(sqlite3.connect(folder/'queue.sqlite',timeout=15)) as c:
            c.row_factory=sqlite3.Row
            with c:yield c
    with db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,song TEXT,seed INTEGER,variation REAL,state TEXT, UNIQUE(song,seed,variation))')
        c.execute("UPDATE tasks SET state='queued' WHERE state='running'")
    stop=threading.Event()
    wake=threading.Event()
    def worker():
        while not stop.is_set():
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                row=c.execute("SELECT * FROM tasks WHERE state='queued' ORDER BY rowid LIMIT 1").fetchone()
                if row:c.execute("UPDATE tasks SET state='running' WHERE id=?",(row['id'],))
            if not row:
                wake.wait(5);wake.clear();continue
            try:
                render(folder,*tuple(row)[:4])
                state='ready'
            except Exception:
                logging.exception('Music job %s',row['id'])
                state='error'
            with db() as c:c.execute('UPDATE tasks SET state=? WHERE id=?',(state,row['id']))
    prev=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(instance):
        async with prev(instance) as data:
            for p in folder.glob('work-*'):
                if p.is_dir() and not p.is_symlink():shutil.rmtree(p,ignore_errors=True)
            threading.Thread(target=worker,daemon=True).start()
            try:yield data
            finally:stop.set();wake.set()
    app.router.lifespan_context=lifespan
    @app.get('/music/')
    def page():return FileResponse(ROOT/'index.html')
    @app.get('/api/music')
    def listing():
        with db() as c:return dict(tracks=tracks,jobs=[dict(r) for r in c.execute('SELECT * FROM tasks ORDER BY rowid DESC')])
    @app.post('/api/music')
    def add(b:Task,request:Request):
        if request.headers.get('x-stepp')!='music' or request.headers.get('sec-fetch-site')=='cross-site':raise HTTPException(403)
        if b.song not in tracks:raise HTTPException(422)
        if b.song not in tracks[7:]:b.seed=25;b.variation=.65
        args=(b.song,b.seed,round(b.variation,2))
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            old=c.execute('SELECT * FROM tasks WHERE song=? AND seed=? AND variation=?',args).fetchone()
            if old and old['state']!='error':return {'existing':True}
            if c.execute("SELECT count(*) FROM tasks WHERE state IN ('running','queued')").fetchone()[0]>=10:raise HTTPException(409)
            if old:c.execute("UPDATE tasks SET state='queued' WHERE id=?",(old['id'],))
            else:c.execute("INSERT INTO tasks VALUES(?,?,?,?,'queued')",(uuid.uuid4().hex,*args))
        wake.set();return {'existing':False}
    @app.get('/api/music/{key}/{ext}')
    def download(key:uuid.UUID,ext:str):
        if ext not in ('mp3','zip'):raise HTTPException(404)
        f=folder/(key.hex+'.'+ext)
        with db() as c:r=c.execute("SELECT song FROM tasks WHERE id=? AND state='ready'",(key.hex,)).fetchone()
        if not r or not f.is_file():raise HTTPException(404)
        return FileResponse(f,filename=r[0]+'.'+ext,content_disposition_type='inline' if ext=='mp3' else 'attachment')
