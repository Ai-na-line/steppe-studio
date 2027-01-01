"""Run with Python + Playwright and its Chromium. Optionally set CHROMIUM_PATH.
Tests mobile files against local fixtures. No outbound requests, account or credentials.
"""
from pathlib import Path
import os
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
MOBILE=ROOT.parent/'mobile' if (ROOT.parent/'mobile').exists() else ROOT
FIXTURE=r"""
const sampleNames=["Путь караванов","Всадники Алтая","Золото сакских курганов","Города на Шёлковом пути","Тайна горного озера"];
const ruLines=["В рассветной тишине над долиной слышен звон колокольчиков.","К полудню караван перешёл перевал и вышел к реке.","Впереди уже видны городские ворота.","На базаре путники обменяют шёлк на соль и чай.","Но за городом их ждёт ещё один перевал.","Кто покажет им дорогу через горы?"];
const enLines=["In the quiet of dawn, bells ring across the valley.","By noon the caravan had crossed the pass and reached the river.","The city gates came into view.","At the market, travelers will trade silk for salt and tea.","Beyond the city another pass awaits them.","Who will guide them through the mountains?"];
const stages=["search","summary","script","images","scenes","voice","montage"];
const defaults={titles:true,cta:true,subs:false,cards:true,motion:true,look:true,score:true,score_vol:.25,ambience:.2,credits:""};
const now=Math.floor(Date.now()/1000);
const dataset=sampleNames.map((name,i)=>{
  const count=[4,5,7,2,0][i], ready=count===7, waiting=i===0||i===3;
  const spent=[2.72,4.18,7.10,1.04,0][i];
  return {
    id:"a1b2c30"+i,name,query:name,updated:now-i*86400,
    status:Object.fromEntries(stages.map((k,n)=>[k,{state:n<count?"done":n===count&&i===1?"running":n===count&&i===3?"waiting":"todo",msg:"",t:now}])),
    spent_usd:spent,auto:{approve:true,max_usd:8,langs:["en"],minutes:6,shots:2},
    costs:spent?[{kind:"кадры",usd:spent*.65},{kind:"сценарий",usd:spent*.27},{kind:"проверка",usd:spent*.08}]:[],
    autopilot:waiting?{state:"waiting",msg:i===0?"ждёт вас: проверьте освещение в сцене 3":"ждёт вас: прочитайте и утвердите сценарий",need:i===0?"frames":"script"}:
      ready?{state:"done"}:i===1?{state:"running",msg:"озвучка на английском языке"}:{},
    script:i===4?null:{title:"The mountain caravan",title_ru:name,est_seconds:34,
      scenes:enLines.map((narration,j)=>({n:j+1,narration,chapter:j<3?"Dawn":"Arrival",shots:[{beat:"План 2. "+ruLines[j]}]}))},
    ru:{edited:[],lines:Object.fromEntries(ruLines.map((s,j)=>[j+1,s])),chapters:{Dawn:"Рассвет",Arrival:"У ворот города"}},
    fact_problems:[],fact_gate:true,stale_shots:i===0?["004_2"]:[],stale_voice:{},running:[],frames:i===0?{"003":{bad:true,problems:[{what:"Слишком тёмный передний план"}]}}:{},
    narrator:"george",timings:{en:[4,6,6,5,8,5]},approval:{script:count>2,images:count>=5},look:{...defaults},file_v:{},images:count>=4?enLines.flatMap((s,j)=>["00"+(j+1)+".png","00"+(j+1)+"_2.png"]):[],
    clips:count>=4?["002.png","001_2.png"]:[],audio_langs:ready?["en"]:[],outputs:ready?["video_en.mp4"]:[],cues:ready?{en:true}:{},seo_files:[],
    pack:ready?{en:{titles:[{title:"Gold of the Steppe: The Lost Treasure",notes:[]},{title:"What Lies Beneath the Ancient Mounds?",notes:[]}]}}:{},
    covers:ready?{en:{pick:0,items:["GOLD","HISTORY","THE STEPPE"].map((text,j)=>({file:"00"+(j+1)+".png",text}))}}:{},
    log:["Проект создан","Подготовлена подборка по теме"]
  };
});
const configSample={narrators:{george:"George",one:"Голос № 1",microsoft:"Microsoft"},version:"5.20",voices:{en:"English",ru:"Русский"},genres:{history:"История",nature:"Природа"},image_usd:.05,tube_langs:{en:"English",ru:"Русский"}};
const qSample={now,today:3,left:2,films:dataset.slice(0,3).map((p,i)=>({id:p.id,name:p.name,on:true,total:12,left:i===0?2:0,have:2,bad:i?[]:[{key:"003",n:3,why:"Нужно проверить вручную"}]})),
  line:[1,4].map(n=>({n,s:1,key:"00"+n,film:dataset[0].name,project:dataset[0].id,by:"",why:n===1?"Первый кадр ролика":"Смена плана",prompt:"Camera follows the caravan through a mountain pass at sunset.",save_as:"scene-00"+n+".mp4"}))};
function fixture(path,method="GET",body={}){
 const [type,id,op,index]=path.split("/");
 const p=dataset.find(x=>x.id===id);
 const copy=obj=>JSON.parse(JSON.stringify(obj));
 if(path==="config")return configSample;
 if(path==="youtube")return {channel:{title:"Steppe Chronicles"}};
 if(path.startsWith("feed?"))return {items:[{title:"Как жили люди в караване",views:167200,hooks:["Вопрос в названии"],channel:"Степные истории",url:"https://youtu.be/example"}]};
 if(path==="clip-queue")return copy(qSample);
 if(type==="clip-queue"&&p){
   const film=qSample.films.find(f=>f.id===id);
   if(method==="PUT")film.on=body.on;
   if(method==="POST")film.bad=film.bad.filter(c=>c.key!==op);
   qSample.line=qSample.line.filter(c=>c.project!==id||film.on);
   qSample.left=qSample.line.length;
   return {};
 }
 if(path==="projects"&&method==="GET")return dataset.map(({id,name,query,updated,status,autopilot,spent_usd})=>copy({id,name,query,updated,status,autopilot,spent_usd}));
 if(method==="POST"&&["projects","take"].includes(path)){
   const fresh=copy(dataset[dataset.length-1]); fresh.id=(0xaaaa0000+dataset.length).toString(16);
   fresh.name=body.name||body.title||"По ссылке"; fresh.query=body.query||fresh.name;fresh.updated=now+dataset.length;
   dataset.unshift(fresh); return fresh;
 }
 if(type==="projects"&&p){
   if(op==="excerpts" && method==="GET"){
     const rows=Array.from({length:12},(_,i)=>({start:i*8,end:i*8+8,text:enLines[i%6],cues:[]}));
     return {rows,source:"b".repeat(24),limit:180,has_text:true,burned:false};
   }
   if(op==="excerpts" && method==="POST")return {ok:true,count:body.spans.length}
   if(method==="GET")return op==="shots"?{prompt:"Camera follows the caravan through a mountain pass at sunset."}:copy(p);
   if(op==="narrator"){p.narrator=body.narrator;return {}}
   if(op==="look"){p.look=body;return {}}
   if(op==="ru"){p.ru.lines[index]=body.text;return {}}
   if(op==="script"){p.script=body.script;return {}}
   if(op==="frames"){p.frames[index].accepted=true;return {}}
   if(op==="title"){p.pack[index].titles[0].title=body.title;return {}}
   if(op==="covers"&&path.split("/").length===5){p.covers[index].pick=Number(path.split("/")[4]);return {}}
 }
 throw Error("Демо без генерации и публикации. Сервер не подключён.");
}

"""
def smoke(b,width):
    context=b.new_context(viewport={'width':width,'height':800},service_workers='block',has_touch=True,is_mobile=True,reduced_motion="reduce")
    p=context.new_page()
    p.set_default_timeout(2800)
    errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    def handler(r):
        path=r.request.url.split("studio.test/")[-1]
        if path in ("m/app.js","m/excerpts.js","m/","m/app.css"):
            r.fulfill(path=MOBILE/(path[2:] or "index.html"))
        elif path.endswith(".png") or ".png?" in path:
            r.fulfill(content_type="image/svg+xml",body='<svg xmlns="http://www.w3.org/2000/svg" width="160" height="90"><rect width="160" height="90" fill="#458"/></svg>')
        else:r.fulfill(status=404)
    p.route("**/*",handler)
    p.add_init_script("""(()=>{
    """+FIXTURE+"""
    window.mock={dataset,log:[],qSample};
    window.fetch=async (url, opts={})=>{
        let method=opts.method||"GET",data=opts.body?JSON.parse(opts.body):{};
        if(method!=="GET")window.mock.log.push([url,method,data]);
        if(window.deny) return Response.json({},{status:401});
        try{return Response.json(fixture(url.slice(5),method,data))}
        catch(err){return Response.json({detail:err.message},{status:400})}
    }
    })();""")
    p.goto("https://studio.test/m/")
    def check():
        assert not errors,errors
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert p.evaluate("!document.querySelector('dialog[open]') || document.querySelector('dialog[open]').scrollWidth<=innerWidth")
    def hit(sel):
        p.locator(sel).first.click()
        check()
    def act(a,v=None):
        hit('[data-do="'+a+'"]'+('' if v is None else '[data-v="'+v+'"]'))
    def close():
        p.keyboard.press('Escape')
        p.wait_for_selector('#sheet',state="hidden")
    def submit():
        hit('#sheet button[type=submit]')
        p.wait_for_selector('#sheet',state="hidden")
    p.wait_for_selector(".film")
    check()
    act("search")
    p.fill("#filmSearch","алтая")
    assert p.locator(".film:visible").count()==1
    act("search")
    act("listFilter","review")
    assert p.locator(".film:visible").count()==2
    act("listFilter","all")
    act("actions","a1b2c302")
    act("pin")
    assert p.locator(".film").first.get_attribute("data-id")=="a1b2c302"
    act("layout");act("sort")
    p.check('input[value="name"]');submit()
    act("layout")
    act("menu");act("theme","light");submit()
    assert p.evaluate("document.documentElement.dataset.theme")=="light"
    act("section","tasks");hit(".panel [data-do=open]")
    p.wait_for_selector(".shot")
    act("filter","issues")
    assert p.locator(".shot").count()==2
    act("view","003");act("nextFrame")
    assert p.get_attribute("#viewer","data-k")=="004_2"
    act("frameDetail")
    act("tab","script")
    p.fill("#sceneSearch","6")
    assert p.locator(".scene:visible").count()==1
    act("edit","6")
    p.fill('[name=t]',"Это пример реплики")
    assert "сек" in p.inner_text("#readTime")
    act("close")
    act("sceneFrame","6")
    p.wait_for_selector("#viewer[open]");act("close")
    act("tab","now");act("look")
    act("preset","lesson")
    assert p.is_checked('input[name=subs]')
    assert p.evaluate("mock.log.length")==0
    submit()
    assert p.evaluate("mock.log[0][2].score_vol")==.12
    assert p.evaluate("mock.dataset[0].look.subs")
    hit(".production summary");act("narrator")
    p.check('input[value="one"]')
    submit()
    assert p.evaluate("mock.dataset[0].narrator")=="one"
    act("single","voice");close()
    act("launch");close()
    act("check");assert p.locator(".checkLine").count()==8
    close();act("home")
    p.wait_for_url("**/#tasks")
    act("section","clips")
    act("prompt");assert p.input_value("#flow").startswith("Camera")
    close();act("toFrame");p.wait_for_selector("#viewer[open]")
    act("close");act("home")
    act("clipMode","films")
    act("toggleFilm");submit()
    assert not p.evaluate("mock.qSample.films[0].on")
    act("clipMode","bad");act("requeue");submit()
    act("section","costs")
    act("ledger","a1b2c302")
    p.wait_for_selector(".stat")
    assert p.locator(".stat").count()==3
    act("open","a1b2c302")
    act("tab","video")
    hit(".timeline summary")
    assert p.locator(".timeline button").count()==6
    assert p.locator(".timeline span").last.inner_text()=="0:29"
    act("mockFeed")
    p.select_option("#compareTitle",index=1)
    assert p.locator(".mockFeed b").first.inner_text().startswith("What")
    submit()
    act("excerpts","en")
    hit('[data-kind=target][data-key="15"]')
    assert p.locator("#cutPicks button").count()==3
    hit("#cutBatch")
    assert "3 клипа" in p.inner_text("#sheet [type=submit]")
    submit()
    action=p.evaluate("mock.log.pop()")
    assert action[:2]==["/api/projects/a1b2c302/excerpts/en","POST"]
    spans=action[2]["spans"]
    assert len(spans)==3 and all(x["last"]-x["first"]==1 for x in spans)
    assert len({i for x in spans for i in range(x["first"],x["last"]+1)})==6
    act("makeShort");close()
    act("publish")
    assert p.input_value('select[name=privacy]')=="private"
    p.select_option("select[name=privacy]","schedule");assert p.is_visible("#pvTime")
    close()
    act("home")
    act("new");act("ideas");hit("#sheet [type=submit]");act("inspire")
    assert p.is_visible("#urlRow")
    act("creation","topic")
    p.fill('input[name=name]',"Новая тема");submit()
    p.wait_for_selector(".now")
    assert p.inner_text('h1')=="Новая тема"
    assert p.evaluate('mock.log.map(x=>x[0])')==["/api/projects/a1b2c300/look","/api/projects/a1b2c300/narrator","/api/clip-queue/a1b2c300","/api/clip-queue/a1b2c300/003","/api/projects"]
    p.evaluate("mock.dataset.length=0")
    act("home")
    act("section","projects")
    p.wait_for_selector(".empty")
    if width==390:
        p.evaluate("""async()=>{
            const timeout=window.setTimeout, fetch=window.fetch;
            window.setTimeout=(fn,ms,...args)=>timeout(fn,ms===12000&&fn!==load?40:ms,...args);
            window.fetch=(_,opts)=>new Promise((_,reject)=>opts.signal.addEventListener("abort",()=>reject(Error("timeout"))));
            await show();
            window.fetch=fetch;window.setTimeout=timeout;
        }""")
        assert "12 секунд" in p.inner_text("#main")
        assert p.is_visible('#main a[href="/healthz"]')
        act("retry")
        p.wait_for_selector(".empty")
        assert not p.is_visible("#offline")
    p.evaluate("window.deny=true; load()")
    p.wait_for_selector("#login")
    check()
    context.close()
    print(width,"OK")
if __name__=="__main__":
    with sync_playwright() as w:
        browser=w.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        for width in [320,390,430,768,1280]:
            smoke(browser,width)
        browser.close()

