"""Local integration test. All Google requests use a mock transport."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import subprocess,os,sqlite3,time,httpx,uuid,json
from datetime import datetime,timezone,timedelta
from fastapi import FastAPI
from fastapi.testclient import TestClient
from races.queue_api import install as races
from shorts.api import install,KEYS

def test_pipeline():
    calls=[]
    def respond(req):
        if req.url.host=='oauth2.googleapis.com':return httpx.Response(200,json={'access_token':'test'})
        if req.url.path.endswith('/channels'):return httpx.Response(200,json={'items':[{'id':'test','snippet':{'title':'Demo'}}]})
        if req.url.path.endswith('/videos') and req.method=='GET':return httpx.Response(200,json={'items':[{'id':'mock','snippet':{'channelId':'test'},'statistics':{'viewCount':'42'}}]})
        if req.method=='POST':
            calls.append(json.loads(req.read()))
            return httpx.Response(200,headers={'location':'https://www.googleapis.com/test'})
        assert req.method=='PUT' and len(req.read())>10000
        return httpx.Response(200,json={'id':'mock','status':calls[-1]['status']})
    real=httpx.Client
    with TemporaryDirectory() as tmp,patch.dict(os.environ,{k:'test' for k in KEYS}):
        base=Path(tmp);app=FastAPI();races(app,base/'races');install(app,base)
        with TestClient(app) as c,patch('shorts.api.httpx.Client',lambda **kw:real(transport=httpx.MockTransport(respond),**kw)):
            def post(p,data):return c.post('/api/shorts'+p,json=data,headers={'x-stepp':'shorts'})
            def rows():return c.get('/api/shorts').json()['rows']
            def wait(state):
                for _ in range(600):
                    if rows()[0]['state']==state:return
                    time.sleep(.1)
                raise AssertionError(rows())
            assert c.get('/shorts/').is_success and c.get('/api/shorts/setup').is_success
            assert post('/channel',{}).json()['id']=='test'
            for _ in range(2):assert post('',{'kind':'logic','seed':27}).is_success
            wait('ready');assert len(rows())==1
            key=rows()[0]['id'];route='/'+key+'/publish'
            assert c.get('/api/shorts/'+key+'/file').content[4:8]==b'ftyp'
            data=dict(channel='test',title='demo',kids=False,visibility='schedule')
            assert post(route,data).status_code==422
            data['when']=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()
            assert post(route,data).status_code==422
            data['reviewed']=True
            assert post(route,data).is_success
            assert post(route,data).status_code==409
            wait('sent')
            assert len(calls)==1 and calls[0]['status']['privacyStatus']=='private' and 'publishAt' in calls[0]['status']
            duplicate=uuid.uuid4().hex
            with sqlite3.connect(base/'shorts'/'jobs.sqlite') as db:
                db.execute("INSERT INTO clips(id,kind,seed,state) VALUES(?,'logic',28,'ready')",(duplicate,))
            (base/'shorts'/(duplicate+'.mp4')).write_bytes((base/'shorts'/(key+'.mp4')).read_bytes())
            res=post('/'+duplicate+'/publish',data)
            assert res.status_code==409 and 'Этот файл' in res.text
            k=uuid.uuid4().hex
            with sqlite3.connect(base/'races'/'queue.db') as db:db.execute("INSERT INTO jobs(id,seed,state) VALUES(?,27,'ready')",(k,))
            (base/'races'/(k+'.mp4')).write_bytes((base/'shorts'/(key+'.mp4')).read_bytes())
            data.update(visibility='private',when=None)
            assert post('/'+k+'/publish',data).status_code==409
            subprocess.run(['ffmpeg','-y','-loglevel','error','-i',str(base/'shorts'/(key+'.mp4')),'-t','10','-c:v','libx264','-preset','ultrafast','-threads','2','-metadata','title=fixture',str(base/'races'/(k+'.mp4'))],check=True)
            res=post('/'+k+'/publish',data);assert res.is_success,res.text
            wait('sent')
            assert len(calls)==2 and 'publishAt' not in calls[1]['status']
            assert post('/stats',{}).json()['mock']['viewCount']=='42'
            assert post('',dict(kind='beam',seed=4)).status_code==422
            assert post('',dict(kind='beam',seed=1)).is_success
            wait('ready')
            assert post('/'+rows()[0]['id']+'/review',{}).json()=={'notes':[]}
            from shorts.lab import values
            assert abs(values('beam',0)[1]-32)<.0001
            assert abs(values('flight',0)[0]-values('flight',0)[1])<.0001
            assert values('swing',1)[0]==values('swing',1)[1]
            from shorts.review import conflicts
            with sqlite3.connect(base/'shorts'/'jobs.sqlite') as db:
                db.execute("UPDATE clips SET state='sent' WHERE kind='beam'")
                assert conflicts(db,'other','film',1,'other')
                assert not conflicts(db,'other','beam',2,'other')
if __name__=='__main__':test_pipeline();print('OK')
