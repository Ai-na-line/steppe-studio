import os,sqlite3,threading,subprocess,sys,uuid,json,shutil,logging
from pathlib import Path
from contextlib import contextmanager,closing,asynccontextmanager
from datetime import datetime,timezone,timedelta
from typing import Literal,Optional
import httpx
from . import lab,review
from fastapi import HTTPException,Request
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field

ROOT=Path(__file__).parent
TITLES={'odd':'Найди отличающееся кольцо за 9 секунд','track':'В каком стакане золотой шар?','logic':'Решишь задачу с фигурами за 9 секунд?','race':'Кто придёт первым? Neon Rush'}
KEYS=['YT_CLIENT_ID','YT_CLIENT_SECRET','YT_REFRESH_TOKEN','YT_CHANNEL_ID','ADMIN_PASS']
class Make(BaseModel):
    kind:Literal['odd','track','logic','beam','flight','swing','film','bridge','quake','tower','dam']
    seed:int=Field(ge=1,le=999999)
class Publish(BaseModel):
    title:str=Field(min_length=1,max_length=100)
    description:str=Field(default='',max_length=1500)
    visibility:Literal['private','public','schedule']
    kids:bool
    when:Optional[datetime]=None
    channel:str
    reviewed:bool=False
    distinct:str=Field(default='',max_length=350)

def access(client):
    token=client.post('https://oauth2.googleapis.com/token',data={
        'client_id':os.environ['YT_CLIENT_ID'],'client_secret':os.environ['YT_CLIENT_SECRET'],
        'refresh_token':os.environ['YT_REFRESH_TOKEN'],'grant_type':'refresh_token'}).raise_for_status().json()
    headers={'Authorization':'Bearer '+token['access_token']}
    channels=client.get('https://www.googleapis.com/youtube/v3/channels',params={'mine':'true','part':'snippet'},headers=headers).raise_for_status().json()['items']
    if len(channels)!=1 or channels[0]['id']!=os.environ['YT_CHANNEL_ID']:
        raise ValueError('Wrong channel')
    return headers,channels[0]['snippet']['title']

def send(client,path,meta,headers):
    init=client.post('https://www.googleapis.com/upload/youtube/v3/videos',
        params={'uploadType':'resumable','part':'snippet,status','notifySubscribers':'false'},
        headers={**headers,'X-Upload-Content-Type':'video/mp4','X-Upload-Content-Length':str(path.stat().st_size)},json=meta)
    init.raise_for_status()
    url=httpx.URL(init.headers['location'])
    if url.scheme!='https' or not url.host.endswith('.googleapis.com'):raise ValueError('Upload host')
    with path.open('rb') as f:
        response=client.put(url,headers={**headers,'Content-Type':'video/mp4','Content-Length':str(path.stat().st_size)},content=f)
    return response.raise_for_status().json()

def install(app,base):
    folder=base/'shorts'
    folder.mkdir(exist_ok=True,parents=True)
    @contextmanager
    def db():
        with closing(sqlite3.connect(folder/'jobs.sqlite',timeout=15)) as c:
            c.row_factory=sqlite3.Row
            with c:yield c
    with db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS clips(id TEXT PRIMARY KEY,kind,seed,state,meta,video,details)')
        c.execute("CREATE TABLE IF NOT EXISTS media_hash(id TEXT PRIMARY KEY,digest TEXT,editor_note TEXT)")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS variants ON clips(kind,seed) WHERE kind!='race'")
        c.execute("UPDATE clips SET state='render' WHERE state='drawing'")
        c.execute("UPDATE clips SET state='check',details='Проверьте YouTube Studio после перезапуска' WHERE state='sending'")
    def path(key,kind):
        return (base/'races' if kind=='race' else folder)/(key+'.mp4')
    def guard(req):
        if req.headers.get('x-stepp')!='shorts' or req.headers.get('sec-fetch-site')=='cross-site':raise HTTPException(403)
    def missing():return [k for k in KEYS if not os.getenv(k)]
    wake=threading.Event();stop=threading.Event()
    def work():
        while not stop.is_set():
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                row=c.execute("SELECT * FROM clips WHERE state IN ('render','upload') ORDER BY state DESC,rowid LIMIT 1").fetchone()
                if row:
                    drawing=row['state']=='render'
                    c.execute("UPDATE clips SET state=? WHERE id=?",('drawing' if drawing else 'sending',row['id']))
            if not row:
                wake.wait(5);wake.clear();continue
            key=row['id'];file=path(key,row['kind']);video=None;info=''
            state='error' if drawing else 'ready'
            try:
                if drawing:
                    if shutil.disk_usage(folder).free<500*1024**2:raise ValueError()
                    subprocess.run([sys.executable,str(ROOT/('lab.py' if row['kind'] in lab.KINDS else 'render.py')),row['kind'],str(row['seed']),str(file)],check=True,timeout=1800)
                    review.inspect_file(file,row['kind'])
                    state='ready'
                else:
                    with db() as c:
                        saved=c.execute('SELECT digest FROM media_hash WHERE id=?',(key,)).fetchone()
                    if saved and saved[0]!=review.inspect_file(file,row['kind']):raise ValueError('Changed file')
                    meta=json.loads(row['meta'])
                    if missing() or meta.pop('channel')!=os.environ['YT_CHANNEL_ID']:raise ValueError()
                    with httpx.Client(timeout=180) as client:
                        headers,name=access(client)
                        when=meta['status'].get('publishAt')
                        if when and datetime.fromisoformat(when)<=datetime.now(timezone.utc)+timedelta(minutes=1):
                            raise ValueError()
                        state='check'
                        result=send(client,file,meta,headers)
                        video=result['id']
                        status=result.get('status',{})
                        info=name+' · '+status.get('privacyStatus','?')+' '+status.get('publishAt','')
                        state='sent'
            except Exception as exc:
                logging.warning('Shorts job %s failed (%s)',key,type(exc).__name__)
                info={'check':'Проверь YouTube Studio перед повтором','ready':'Проверь подключение канала и время','error':'Ошибка рендера'}[state]
                if isinstance(exc,httpx.HTTPStatusError):info+=' · HTTP '+str(exc.response.status_code)
            with db() as c:c.execute('UPDATE clips SET state=?,video=?,details=? WHERE id=?',(state,video,info,key))
    prev=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(instance):
        async with prev(instance) as state:
            threading.Thread(target=work,daemon=True).start()
            try:yield state
            finally:stop.set();wake.set()
    app.router.lifespan_context=lifespan
    @app.get('/shorts/')
    def panel():
        from fastapi.responses import HTMLResponse
        html=(ROOT/'index.html').read_text(encoding='utf8')
        block="""<article style="margin:18px 0"><b>Steppe Factory · локальная серия</b>
        <p>Кольца, стаканы, логика, балки и траектории. По одному новому выпуску каждого формата. Для двух опытов есть по три сценария. Готовые видео появятся ниже без публикации.</p>
        <button id="batchLocal">Собрать до 5 роликов</button><p role="status" id="batchResult"></p></article>
        <script>
        document.getElementById('batchLocal').onclick=async function(){
          this.disabled=true
          const note=document.getElementById('batchResult')
          try{
            const r=await api('/factory',{})
            note.textContent='В очереди новых роликов — '+r.added+'. Исчерпано форматов — '+r.exhausted+'.'
            await refresh()
          }catch(e){note.textContent=e.message}finally{this.disabled=false}
        }
        </script>"""
        return HTMLResponse(html.replace('</nav>','</nav>'+block,1))
    @app.post('/api/shorts/factory')
    def factory(request:Request):
        guard(request)
        if shutil.disk_usage(folder).free<600*1024**2:raise HTTPException(409,'Недостаточно места')
        from .render import plan
        added=0
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute("SELECT 1 FROM clips WHERE state IN ('render','drawing')").fetchone():
                raise HTTPException(409,'Дождитесь завершения текущего рендера')
            for kind in ('odd','track','logic','beam','flight'):
                used={r[0] for r in c.execute('SELECT seed FROM clips WHERE kind=?',(kind,))}
                lab_kind=kind in lab.STORIES
                seen=set() if lab_kind else {repr(plan(kind,i)) for i in used}
                for seed in range(1,4 if lab_kind else 1000000):
                    if seed in used or (not lab_kind and repr(plan(kind,seed)) in seen):continue
                    c.execute("INSERT INTO clips VALUES(?,?,?,'render',NULL,NULL,'')",(uuid.uuid4().hex,kind,seed))
                    added+=1
                    break
        wake.set()
        return dict(added=added,exhausted=5-added)
    @app.get('/api/shorts')
    def clips():
        with db() as c:rows=[dict(r) for r in c.execute('SELECT id,kind,seed,state,video,details FROM clips ORDER BY rowid DESC')]
        seen={r['id'] for r in rows}
        with closing(sqlite3.connect(base/'races'/'queue.db')) as c:
            for key,seed in c.execute("SELECT id,seed FROM jobs WHERE state='ready' ORDER BY rowid DESC"):
                if key not in seen:rows.append(dict(id=key,kind='race',seed=seed,state='ready'))
        for r in rows:
            kind=r['kind']
            r['title']=lab.title(kind,r['seed']) if kind in lab.KINDS else TITLES[kind]+' #Shorts'
            if kind in lab.KINDS:
                r['description']='Original educational simulation with synthetic narration. Idealized models, not design advice.'
                if kind in lab.spatial.STUDIES:
                    r['description']={
                        'bridge':'A 6 m rigid deck rotates under gravity about an ideal hinge after support loss. Slow motion. No fracture or impact model.',
                        'quake':'A 1 Hz pulse drives two ideal oscillators with damping ratios of 2% and 20%. Roof motion is magnified six times. This is a shake table comparison, not an earthquake forecast.',
                        'tower':'A 1 m wide, 4 m tall rigid block is released at 10 and 20 degrees. Rotation is slowed down. No sliding or rebound.',
                        'dam':'The Ritter solution for an instantaneous gate release onto a flat, dry channel. One second of model time is stretched to nine seconds.'
                    }[kind]+'\n\n'+r['description']
                if kind=='film':
                    r['description']+='\n\n'+'\n'.join(f'{20*j//60}:{20*j%60:02} '+lab.STORIES[k][i][0] for j,(k,i) in enumerate(lab.episodes(kind,1)))
        return dict(rows=rows,missing=missing())
    @app.post('/api/shorts')
    def make(b:Make,request:Request):
        guard(request)
        if b.kind in lab.KINDS and b.seed>(3 if b.kind in lab.STORIES else 1):raise HTTPException(422,'Выбери опыт из списка')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute("SELECT count(*) FROM clips WHERE state='render'").fetchone()[0]>=20:raise HTTPException(409,'Очередь занята')
            c.execute("INSERT OR IGNORE INTO clips VALUES(?,?,?,'render',NULL,NULL,'')",(uuid.uuid4().hex,b.kind,b.seed))
            c.execute("UPDATE clips SET state='render',details='' WHERE kind=? AND seed=? AND state='error'",(b.kind,b.seed))
        wake.set();return {'ok':True}
    @app.get('/api/shorts/{key}/file')
    def download(key:uuid.UUID):
        file=path(key.hex,'short')
        if not file.is_file():raise HTTPException(404)
        return FileResponse(file,media_type='video/mp4')
    @app.post('/api/shorts/channel')
    def channel(request:Request):
        guard(request)
        if missing():raise HTTPException(409,'Настрой OAuth и пароль панели')
        try:
            with httpx.Client(timeout=15) as client:return {'name':access(client)[1],'id':os.environ['YT_CHANNEL_ID']}
        except Exception:raise HTTPException(409,'Не удалось подтвердить канал. Проверь OAuth и ID.')
    def media(key):
        with db() as c:r=c.execute('SELECT kind,seed FROM clips WHERE id=?',(key,)).fetchone()
        if r:return r['kind'],r['seed']
        with closing(sqlite3.connect(base/'races'/'queue.db')) as races:
            race=races.execute("SELECT seed FROM jobs WHERE id=? AND state='ready'",(key,)).fetchone()
        if not race:raise HTTPException(404)
        return 'race',race[0]
    @app.post('/api/shorts/{key}/review')
    def inspect(key:uuid.UUID,request:Request):
        guard(request)
        kind,n=media(key.hex)
        try:
            digest=review.inspect_file(path(key.hex,kind),kind)
            with db() as c:notes=review.conflicts(c,key.hex,kind,n,digest)
        except (ValueError,subprocess.SubprocessError) as exc:raise HTTPException(409,'Проверка не пройдена · '+str(exc)[:125])
        return dict(notes=notes)
    @app.post('/api/shorts/stats')
    def stats(request:Request):
        guard(request)
        if missing():raise HTTPException(409,'Подключи канал')
        with db() as c:ids=[r[0] for r in c.execute("SELECT video FROM clips WHERE state='sent' AND video IS NOT NULL ORDER BY rowid DESC LIMIT 50")]
        if not ids:return {}
        try:
            with httpx.Client(timeout=20) as client:
                headers,_=access(client)
                items=client.get('https://www.googleapis.com/youtube/v3/videos',headers=headers,params={'part':'statistics,snippet','id':','.join(ids)}).raise_for_status().json()['items']
                return {r['id']:r['statistics'] for r in items if r['snippet']['channelId']==os.environ['YT_CHANNEL_ID']}
        except Exception:raise HTTPException(409,'Не удалось получить статистику')
    @app.post('/api/shorts/{key}/publish')
    def publish(key:uuid.UUID,b:Publish,request:Request):
        guard(request)
        if missing() or b.channel!=os.environ['YT_CHANNEL_ID']:raise HTTPException(409,'Проверь канал')
        if not b.title.strip() or any(x in b.title+b.description for x in '<>') or len(b.description.encode())>5000:raise HTTPException(422,'Проверь название и описание')
        status={'privacyStatus':'public' if b.visibility=='public' else 'private','selfDeclaredMadeForKids':b.kids}
        if b.visibility=='schedule':
            if not b.when or not b.when.tzinfo or b.when<datetime.now(timezone.utc)+timedelta(minutes=5):raise HTTPException(422,'Выбери время минимум через 5 минут')
            status['publishAt']=b.when.astimezone(timezone.utc).isoformat()
        kind,n=media(key.hex)
        try:digest=review.inspect_file(path(key.hex,kind),kind)
        except (ValueError,subprocess.SubprocessError):raise HTTPException(409,'Проверь MP4')
        if b.visibility!='private' and not b.reviewed:raise HTTPException(422,'Проверь права и содержание')
        meta=json.dumps(dict(channel=b.channel,snippet=dict(title=b.title.strip(),description=b.description,categoryId='27' if kind in lab.KINDS else '24'),status=status))
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            try:notes=review.conflicts(c,key.hex,kind,n,digest)
            except ValueError as exc:raise HTTPException(409,str(exc))
            if notes and b.visibility!='private' and len(b.distinct.strip())<15:raise HTTPException(409,'Укажи содержательное отличие от предыдущих выпусков')
            c.execute('INSERT OR REPLACE INTO media_hash VALUES(?,?,?)',(key.hex,digest,b.distinct.strip()))
            r=c.execute('SELECT kind,state FROM clips WHERE id=?',(key.hex,)).fetchone()
            if not r:
                with closing(sqlite3.connect(base/'races'/'queue.db')) as races:
                    race=races.execute("SELECT seed FROM jobs WHERE id=? AND state='ready'",(key.hex,)).fetchone()
                if not race or not path(key.hex,'race').exists():raise HTTPException(404)
                c.execute("INSERT INTO clips VALUES(?,'race',?,'ready',NULL,NULL,'')",(key.hex,race[0]))
            if not c.execute("UPDATE clips SET state='upload',meta=?,details='' WHERE id=? AND state='ready'",(meta,key.hex)).rowcount:raise HTTPException(409,'Ролик уже отправлен или занят')
        wake.set();return {'ok':True}
    @app.get('/api/shorts/setup')
    def setup():return FileResponse(ROOT/'connect_youtube.py',filename='connect_youtube.py')
