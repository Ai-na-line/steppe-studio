"""Single-worker render queue for Steppe Studio's single Uvicorn process."""
import logging, os, shutil, sqlite3, subprocess, sys, threading, uuid
from contextlib import closing, contextmanager
from pathlib import Path
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent

class Batch(BaseModel):
    seed: int = Field(ge=1, le=999999)
    players: int = Field(ge=2, le=4)
    theme: int = Field(ge=0, le=2)
    duration: int = Field(ge=10, le=30)
    intro: int = Field(ge=0, le=1)
    music: int = Field(ge=0, le=2)
    course: int = Field(default=0,ge=0,le=2)
    level: int = Field(default=1,ge=0,le=2)
    camera: int = Field(default=0,ge=0,le=2)
    roster: str = Field(default="0123",pattern=r"^[0-9a-j]{4}$")
    count: int = Field(ge=1, le=100)

def install(app, folder):
    folder=folder.resolve()
    folder.mkdir(parents=True,exist_ok=True)
    wake=threading.Event()
    stop=threading.Event()
    @contextmanager
    def db():
        with closing(sqlite3.connect(folder/'queue.db',timeout=15)) as con:
            con.row_factory=sqlite3.Row
            with con:
                yield con
    with db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,seed,players,theme,duration,intro,music,state,progress)')
        columns={r[1] for r in c.execute("PRAGMA table_info(jobs)")}
        for key,default in [('course','0'),('level','1'),('camera','0'),('roster',"'0123'")]:
            if key not in columns:
                c.execute(f"ALTER TABLE jobs ADD COLUMN {key} DEFAULT {default}")
        c.execute("UPDATE jobs SET state='queued',progress=0 WHERE state='rendering'")

    def worker():
        while not stop.is_set():
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                row=c.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY rowid LIMIT 1").fetchone()
                if row:
                    c.execute("UPDATE jobs SET state='rendering' WHERE id=?",(row['id'],))
            if not row:
                wake.wait(5)
                wake.clear()
                continue
            key=row['id']
            out=folder/key
            state='error'
            try:
                if shutil.disk_usage(folder).free<500*1024**2:
                    raise RuntimeError('Insufficient free space')
                out.mkdir(exist_ok=True)
                args=[str(row[k]) for k in ('seed','players','theme','duration','intro','music','course','level','camera','roster')]
                with subprocess.Popen([sys.executable,str(ROOT/'render.py'),*args],cwd=out,
                                      stdout=subprocess.PIPE,text=True) as process:
                    for line in process.stdout:
                        with db() as c:
                            c.execute('UPDATE jobs SET progress=? WHERE id=?',(int(line),key))
                    if process.wait():
                        raise RuntimeError('Failed render')
                mp4=out/'NeonRace_3D.mp4'
                subprocess.run(['ffprobe','-v','error','-show_entries','format=duration',str(mp4)],check=True,stdout=subprocess.DEVNULL)
                os.replace(mp4,folder/(key+'.mp4'))
                state='ready'
            except Exception:
                logging.exception('Render failed %s',key)
            finally:
                shutil.rmtree(out,ignore_errors=True)
                with db() as c:
                    c.execute('UPDATE jobs SET state=?,progress=? WHERE id=?',(state,100 if state=='ready' else 0,key))

    from contextlib import asynccontextmanager
    previous=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(instance):
        async with previous(instance) as state:
            threading.Thread(target=worker,daemon=True).start()
            try: yield state
            finally:
                stop.set()
                wake.set()
    app.router.lifespan_context=lifespan
    @app.get('/api/races')
    def jobs():
        with db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM jobs ORDER BY rowid DESC")]

    def verify(request):
        if request.headers.get('x-stepp')!='race' or request.headers.get('sec-fetch-site')=='cross-site':
            raise HTTPException(403)

    @app.post('/api/races')
    def enqueue(b:Batch,request:Request):
        verify(request)
        if b.duration not in (10,15,30):
            raise HTTPException(422)
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            active=c.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','rendering')").fetchone()[0]
            if active+b.count>100:
                raise HTTPException(409,'В очереди может быть до 100 роликов')
            if shutil.disk_usage(folder).free<(500+40*(active+b.count))*1024**2:
                raise HTTPException(507,'Недостаточно места на диске')
            for i in range(b.count):
                c.execute("INSERT INTO jobs(id,seed,players,theme,duration,intro,music,state,progress,course,level,camera,roster) VALUES(?,?,?,?,?,?,?,'queued',0,?,?,?,?)",(uuid.uuid4().hex,(b.seed+i-1)%999999+1,b.players,b.theme,b.duration,b.intro,b.music,b.course,b.level,b.camera,b.roster))
        wake.set()
        return {'queued':b.count}

    @app.get('/api/races/{key}')
    def download(key:uuid.UUID):
        with db() as c:
            r=c.execute("SELECT seed FROM jobs WHERE id=? AND state='ready'",(key.hex,)).fetchone()
        if not r: raise HTTPException(404)
        return FileResponse(folder/(key.hex+'.mp4'),filename=f"Stepp-{r['seed']}.mp4")

    @app.delete('/api/races/{key}')
    def delete(key:uuid.UUID,request:Request):
        verify(request)
        with db() as c:
            if not c.execute("DELETE FROM jobs WHERE id=? AND state!='rendering'",(key.hex,)).rowcount:
                raise HTTPException(409)
            (folder/(key.hex+'.mp4')).unlink(missing_ok=True)
        return {'ok':True}

    app.mount('/race',StaticFiles(directory=str(ROOT/'web'),html=True),name='race')
