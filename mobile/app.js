"use strict";
/* Steppe Studio на телефоне: пульт к студии. Вся работа идёт на сервере, здесь только просмотр и решения. */
const STAGES = [["search", "Поиск"], ["summary", "Сводка"], ["script", "Сценарий"], ["images", "Кадры"], ["scenes", "Анимация"], ["voice", "Озвучка"], ["montage", "Монтаж"]];
const TABS = [["now", "Обзор", "M4 6h16M4 12h16M4 18h10"], ["script", "Сценарий", "M6 3h9l4 4v14H6zM9 11h7M9 15h7"], ["frames", "Кадры", "M3 5h18v14H3zM3 16l5-5 4 4 3-3 6 5"], ["video", "Видео", "M7 4l13 8-13 8z"]];
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const svg = d => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
const usd = n => "$" + Number(n || 0).toFixed(2);
const pad = n => String(n).padStart(3, "0");
const plural = (n, a, b, c) => n + " " + (n % 10 == 1 && n % 100 != 11 ? a : n % 10 > 1 && n % 10 < 5 && (n % 100 < 10 || n % 100 > 20) ? b : c);

let CFG = null, P = null, LIST = null, tab = "now", scriptEn = false, logOpen = false, timer = 0, seq = 0, drawn = "", TUBE = null, pubLang = "", parts = {};

class Offline extends Error {}
class Locked extends Error {}
async function api(path, method = "GET", body) {
  let r, j;
  // Do not repeat writes or time out long-running server actions.
  const control=new AbortController();
  const wait=method==="GET" && /^(config|projects(\/[a-f0-9]{8})?|clip-queue|youtube)$/.test(path);
  const alarm=wait?setTimeout(()=>control.abort(),12000):0;
  try {
    r = await fetch("/api/" + path, {method, signal:control.signal, headers: {"X-Studio-App": "1", ...(body ? {"Content-Type": "application/json"} : {})}, body: body && JSON.stringify(body)});
    j = await r.json().catch(e=>{if(control.signal.aborted)throw e;return {}});
  } catch {
    $("#offline").hidden = false;
    throw new Offline(control.signal.aborted?"Сервер не ответил за 12 секунд":"Нет связи со студией");
  } finally { clearTimeout(alarm); }
  $("#offline").hidden = true;
  if (r.status == 401 && path != "mobile/login") throw new Locked("Нужно войти");
  if (!r.ok) throw new Error(typeof j.detail == "string" ? j.detail : r.status >= 500 ? "Студия не отвечает, попробуйте ещё раз" : "Проверьте введённые данные");
  return j;
}
let toastTimer;
function hush() { const t = $("#toast"); clearTimeout(toastTimer); t.classList.remove("on"); if (t.hidePopover) t.hidePopover(); }
function toast(text) {      // popover показывает сообщение поверх открытого окна
  const t = $("#toast"); hush(); t.textContent = text; t.classList.add("on"); if (t.showPopover) t.showPopover();
  toastTimer = setTimeout(hush, text.length>50?5500:2400);
}
function fail(e) { if (e instanceof Locked) login(); else toast(e.message); }

/* ---------- данные проекта ---------- */
const ruText = c => ((P.ru || {}).lines || {})[c.n] || "";     // русский текст сцены: по нему человек читает и утверждает
const shotsOf = c => [{beat: ""}, ...(c.shots || [])].map((h, i) => ({beat: h.beat, n: c.n, i, key: i ? `${pad(c.n)}_${i + 1}` : pad(c.n), text: ruText(c) || c.narration}));
const allShots = () => P.script ? P.script.scenes.flatMap(shotsOf) : [];
const busy = () => (P.running || []).length > 0 || (P.autopilot || {}).state == "running";
const badFrames = () => Object.entries(P.frames || {}).filter(([, r]) => r.bad && !r.accepted).map(([k]) => k);
const clipOf = k => P.clips.find(f => f.startsWith(k + "."));
const ver = path => `?t=${(P.file_v || {})[path] || 0}`;
const hasImage = k => P.images.includes(k + ".png");
const file = (dir, name) => `/files/${P.id}/${dir}/${encodeURIComponent(name)}`;

/* ---------- переходы ---------- */
let queueData, requestID=0;
if("scrollRestoration" in history)history.scrollRestoration="manual";
function route() {
  if (["#clips","#costs","#tasks"].includes(location.hash)) return {page:location.hash.slice(1)};
  const m = location.hash.match(/^#([a-f0-9]{8})(?:\/(\w+))?$/);
  return m ? {id: m[1], tab: TABS.some(t => t[0] == m[2]) ? m[2] : "now"} : {id: null};
}
async function show() {
  clearTimeout(timer);
  const mine = ++seq, r = route();
  if(r.id!==editingPage){
    frameFilter="all";sceneQuery="";logOpen=false;productionOpen=false;pubLang="";editingPage=r.id;
  }
  if(!r.id){
    requestedKey="";
    if((r.page||"")===parentPage && pageScroll)returnTop=true;
  }
  if(r.id)pref("last",r.id);
  scrollTo(0,0);
  for (const d of ["#sheet", "#viewer"]) if ($(d).open) $(d).close();
  if (r.id && P && P.id == r.id) { tab = r.tab; drawn = ""; draw(); scrollTo(0, 0); }
  else { P = null; drawn = ""; tab = r.tab || "now"; $("#tabs").hidden = true; $("#head").innerHTML = "<h1>Steppe Studio</h1>"; $("#main").innerHTML = `<p class="mute">Загружаю…</p>`; }
  await load(mine);
  if(mine!==seq)return;
  if(!r.id && returnTop)scrollTo(0,pageScroll);
  if(!r.id){
    if(returnCard&&!r.page){
      const card=$('.film[data-id="'+returnCard.id+'"] .cardOpen');
      if(card && card.getClientRects().length){
        card.focus({preventScroll:true});
        scrollBy(0,card.getBoundingClientRect().top-returnCard.top);
      }
    }
    pageScroll=0;parentPage="";returnTop=false;returnCard=null;
  }
  if(r.id && P)jumpToFrame();
}
async function load(mine = seq) {
  clearTimeout(timer);
  const r = route(), token=++requestID;
  try {
    if (!CFG) CFG = await api("config");
    const data = await api(r.page==="clips" ? "clip-queue" : r.id ? "projects/" + r.id : "projects");
    if (mine != seq || token!==requestID) return;
    if (r.page==="clips") {
      queueData=data;
      try{const recent=await api("projects");if(mine===seq&&token===requestID)LIST=recent}catch(err){if(err instanceof Locked)throw err}
    } else if (r.id) P = data; else LIST = data;
    if (r.id && tab == "video" && !(TUBE && TUBE.channel)) {
      try{const channel=await api("youtube");if(mine===seq&&token===requestID)TUBE=channel}
      catch(e){if(e instanceof Locked)throw e;TUBE={unavailable:true}}
    }
    if (mine != seq || token!==requestID) return;
    draw();
  } catch (e) {
    if (mine != seq || token!==requestID) return;
    if (e instanceof Locked) return login();
    if(drawn && !(e instanceof Offline))toast(e.message);
    if (!drawn) $("#main").innerHTML = `<section class="empty" role="alert"><b>${esc(e.message)}</b>
      ${e instanceof Offline?'<p>Проверьте подключение к сети студии. Для удалённого входа проверьте Tailscale на телефоне и сервере.</p>':""}
      <div class="row"><button data-do="retry">Повторить</button><a href="/healthz" target="_blank" rel="noopener" class="quiet btn">Проверить сервер</a></div>
      ${r.id?'<button class="text" data-do="home">К списку проектов</button>':""}</section>`;
  }
  if (mine == seq && token===requestID && !document.hidden) timer = setTimeout(load, r.id && P && busy() ? 4000 : 12000);
}
function part(sel, html) {      // обновить только изменившуюся часть: видео не прерывается, пока грузится публикация
  if (parts[sel] == html) return;
  const box = $(sel);
  const player=[...box.querySelectorAll("video")].find(v=>!v.paused);
  if(player){
    if(!player.dataset.pending){
      player.dataset.pending="1";
      player.addEventListener("pause",()=>{
        delete player.dataset.pending;
        if(player.isConnected && tab==="video" && P)part("#films",vVideo());
      },{once:true});
    }
    return;
  }
  const x = (box.querySelector(".covers") || {}).scrollLeft;
  parts[sel] = html; box.innerHTML = html;
  if (x) box.querySelector(".covers")?.scrollTo(x, 0);
}
function draw() {
  const state = JSON.stringify([route().page, route().page==="clips"&&queueData?[queueData.films,queueData.line,queueData.today]:null, tab, frameFilter, scriptEn, P || LIST, TUBE, pubLang, pushOn]);
  if (state == drawn) return;
  const same = drawn && P && tab == "video" && $("#films");
  drawn = state;
  if (!P) return drawList();
  $("#head").innerHTML = `<button class="icon" data-do="home" aria-label="Назад">${svg("M15 5l-7 7 7 7")}</button><h1>${esc(P.name)}</h1>${tool("tasks","Перед публикацией","check")}`;
  $("#tabs").setAttribute("aria-label","Разделы ролика");
  $("#tabs").hidden = false;
  const mark = {script: (P.fact_problems || []).length && P.script && P.fact_gate, frames: badFrames().length};
  $("#tabs").innerHTML = TABS.map(([k, t, d]) => `<button data-do="tab" data-v="${k}" class="${mark[k] ? "dot" : ""}" ${k == tab ? 'aria-current="page"' : ""}>${svg(d)}${t}</button>`).join("");
  if (tab !== "video") {
    const focus=document.activeElement?.id==="sceneSearch", pos=focus?document.activeElement.selectionStart:0;
    $("#main").innerHTML = {now: vNow, script: vScript, frames: framesPanel}[tab]();
    if($("#sceneSearch")){
      findScenes();
      if(focus){$("#sceneSearch").focus({preventScroll:true});$("#sceneSearch").setSelectionRange(pos,pos)}
    }
    return;
  }
  if (!same) { parts = {}; $("#main").innerHTML = `<div id="films"></div><div id="pub"></div>`; }
  part("#films", vVideo()); part("#pub", vPub());
}


/* Векторные заставки. Сцена встраивается в оболочку без запросов к CDN. */
const paths = {
  search:"M18 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M16 15l5 6",
  settings:"M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  new:"M5 12h14M12 5v14", close:"M5 5l14 14M5 19L19 5", right:"M9 5l7 7-7 7", left:"M15 5l-7 7 7 7",
  arrow:"M4 12h16m-7-7 7 7-7 7", tasks:"M9 5H5a2 2 0 0 0-2 2v13h16V9M9 11l3 3L21 4",
  costs:"M3 8V6l15-3v5M3 8h18v13H3zM21 12h-6v5h6M17.5 14.5h.1",
  clips:"M2 8l18-5 1 4L3 12zM3 12h18v9H3zm3-5 4 3m3-5 4 3",
  projects:"M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zM3 11h18",
  grid:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  list:"M4 5h16M4 12h16M4 19h16", sort:"M4 6h16M4 12h11M4 18h6",
  pin:"M15 3l6 6-3 1-4 5-1 4-8-8 4-1 5-4zM9 15l-6 6",
  more:"M5 12h.1M12 12h.1M19 12h.1", tune:"M12 2l2.3 7.7L22 12l-7.7 2.3L12 22l-2.3-7.7L2 12l7.7-2.3zM20 2v4m-2-2h4",
  check:"M4 12l5 5L20 6", play:"M7 4l13 8-13 8z", copy:"M8 8h12v13H8zM4 16H3V3h12v1",
  clock:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
  image:"M3 4h18v16H3zM3 17l6-7 5 6 3-3 4 4M16 8h.2",
  mark:"M5 4h14v17l-7-5-7 5z", edit:"M4 20l1-5L16 4l4 4L9 19zM13 7l4 4",
  bell:"M4 17c4-4-1-13 8-13s4 9 8 13zM10 20q2 3 4 0", back:"M20 12H4m7-7-7 7 7 7",
  link:"M9 15l6-6m-3-2 3-3a4 4 0 0 1 6 6l-3 3M6 11l-3 3a4 4 0 0 0 6 6l3-3",
  refresh:"M20 6v5h-5M4 18v-5h5M20 11a8 8 0 0 0-15-3M4 13a8 8 0 0 0 15 3"
};
const icon = k => svg(paths[k]);
const tool = (key, label, action=key, value="", attr="") => `<button type="button" class="icon i-${key}" aria-label="${esc(label)}" title="${esc(label)}" data-do="${action}" data-v="${esc(value)}" ${attr}>${icon(key)}</button>`;
const brand = `<span class="logo" aria-hidden="true"><svg viewBox="0 0 36 36"><path fill="currentColor" d="M1 29 14 6l5 9-8 14zm14 0 9-16 11 16z"/><circle fill="currentColor" cx="26" cy="7" r="3.6"/></svg></span><h1>Steppe <span>Studio</span></h1>`;
const tones = [
  ["534269","fb8059","ffda8b","bc6060","853b51","482542","211a30"],
  ["102e51","327f98","f6be8a","498394","325879","143854","081c33"],
  ["302758","a579aa","fbb58e","8c6393","5a457b","332759","181632"],
  ["233745","649992","f2dd99","5d8774","295962","123c45","0a1c2b"],
  ["462943","cd5b42","ffbd63","aa4942","6f3445","44243a","23182d"]
];
const horse = `<path d="M-52 4q-8-13 4-19l13-1 15 1q17-2 23-15l-1-7 5 5 3-4 1 6 14 13-2 5-6 1-8-6-5 19-7 5 4 22 4 7-6-1-3-8-5-19-2 7 1 19-5 2 1-14-3-15q-12 6-24 1l-9 11-2 14-5 3 3-20 5-9-9 10-10 17-5 1 9-20zM-49-12Q-70-24-68 2q1 9-6 15 10-1 13-19 2-10 11-6z"/>
<path d="M-30-16l3-18 6-5-1-6 2-6 5-2 5 3 1 4-2 6-3 1 7 12 10 3-1 3-13-2-3-5 4 13-4 7-1 11-7 1 3-17-16-1-19-7q16-2 23-12z"/>
<path d="M-22-37q-23 12-40 7l-7 4q29 5 50-4M-24-48l19-1-3 2-16 1z"/>`;
const artCache = new Map();
function landscape(tone=0, hero=false) {
  const id = (hero?"scene":"tile")+tone;
  if(artCache.has(id)) return artCache.get(id);
  const [sky,mid,light,far,hill,ridge,ink]=tones[tone];
  let seed=tone*107+21;
  const rand=()=> (seed=seed*16807%2147483647)/2147483647;
  function range(nodes, color, rough) {
    let d="M0 300";
    for(let i=1;i<nodes.length;i++) {
      const [a,b]=nodes[i-1], [x,y]=nodes[i];
      for(let j=a;j<x;j+=5) d+="L"+j+" "+Math.round(b+(y-b)*(j-a)/(x-a)+rand()*rough);
    }
    return `<path fill="#${color}" d="${d}L810 300Z"/>`;
  }
  const clouds=Array.from({length:28},()=>`<path opacity=".25" fill="#ffeab3" d="M${Math.floor(750*rand())} ${Math.floor(rand()*121+20)}l${Math.floor(75*rand()+15)} -2 21 2 -23 1Z"/>`).join("");
  const grass=Array.from({length:105},()=>{
    const x=Math.floor(rand()*535+265);
    return `M${x} ${Math.round(246+12*Math.sin((x-300)*.015))}l${Math.round(4*rand())} -${Math.floor(9*rand()+1)} 0 16z`;
  }).join("");
  // SVG как data URI, у каждой карточки своя область имён градиентов.
  const sun = 566+tone*26;
  const scene=`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 300">
    <defs><linearGradient id="s" x2="0" y2="1"><stop stop-color="#${sky}"/><stop offset=".4" stop-color="#${mid}"/><stop offset=".63" stop-color="#${light}"/><stop offset="1" stop-color="#${hill}"/></linearGradient>
    <radialGradient id="a"><stop stop-color="#ffefac" stop-opacity=".94"/><stop offset="1" stop-color="#ffaf63" stop-opacity="0"/></radialGradient>
    <linearGradient id="d" x2="0" y2="1"><stop stop-color="#fffbd8"/><stop offset="1" stop-color="#ffcb73"/></linearGradient></defs>
    <rect width="800" height="300" fill="url(#s)"/><circle cx="${sun}" cy="126" r="193" fill="url(#a)"/><circle cx="${sun}" cy="126" r="59" fill="url(#d)"/>
    ${clouds}
    ${range([[0,90],[290,156],[373,109],[400,124],[464,93],[480,116],[515,136],[545,126],[600,161],[652,128],[676,137],[750,90],[800,115]],far,9)}
    <path fill="#ffdcad" opacity=".68" d="m423 118 41-25 14 23-15-13-2 11-5-8-9 9 1-7zM717 114l33-24 23 13-19-6-4 9-7-6z"/>
    ${range([[0,105],[270,151],[350,125],[438,171],[450,166],[480,183],[526,168],[573,185],[657,152],[678,155],[744,130],[800,95]],hill,5)}
    <path fill="#${light}" opacity=".65" d="M340 181h321l-120 7 55 4-77 5 45 9-51 18-83-18z"/>
    <path fill="#${far}" d="M305 182l170 2 49 3-56 2 82 9-76 11-114 7z"/>
    ${range([[0,104],[380,176],[521,217],[628,181],[690,171],[746,154],[800,149]],ridge,4)}
    <g fill="none" stroke="#${ink}" stroke-width="2" stroke-linecap="round"><path d="M475 58q9 0 14 6 3-9 13-10M504 43q6 0 9 4 3-6 9-7M463 76q5 0 8 4 2-5 7-6M684 66q6-2 10 2 2-6 10-8"/></g>
    <g fill="#${ink}"><path d="M0 178Q280 180 440 250Q501 274 596 228Q664 205 800 240V300H0Z"/>
    ${hero?`<path d="${grass}"/><g transform="translate(641 188) scale(.99)">${horse}</g><g transform="translate(548 225) scale(.53)">${horse}</g>`:tone%2?`<g transform="translate(626 191) scale(1.18)">${horse}</g>`:`<path d="M579 247v-35l6-4q3-24 43-31l-1-12 6-1 2 13q33 4 44 28l5 3v36zM705 252V118l-4-12 8-22 8 22-4 12 6 129zM522 257V147l-2-7 6-16 6 16-3 7 5 112z"/>`}
    </g></svg>`;
  const src="data:image/svg+xml,"+encodeURIComponent(scene).replaceAll("'","%27");
  artCache.set(id,src);
  return src;
}
function hero(kicker,title,foot="",tone=0) {
  return `<section class="horizon"><img class="sky" alt="" src="${landscape(tone,true)}"><div class="horizonBody"><small>${esc(kicker)}</small><h2>${esc(title)}</h2>${foot}</div></section>`;
}



/* На устройстве храним только настройки и id закреплённых роликов. */
function getPref(key, fallback=""){
  try {return localStorage.getItem("steppe.m."+key) || fallback} catch {return fallback}
}
function pref(key, value){
  try {localStorage.setItem("steppe.m."+key,value)} catch {}
}
let listFilter="all", listQuery="", listOrder=getPref("order","priority"), layout=getPref("layout","list");
let pins = new Set(getPref("pins").split(",").filter(Boolean)), searchOpen=false;
let parentPage="", pageScroll=0, returnTop=false, frameFilter="all", sceneQuery="", editingPage="";
const toTime = t => t ? new Date(t*1000).toLocaleDateString("ru-RU",{day:"numeric",month:"short"}) : "";
const groups = {all:"Все", review:"Проверить",active:"В работе",ready:"Готовы",draft:"Черновики",pinned:"Избранное"};
const orders = {priority:"Сначала важные",date:"По обновлению",name:"По названию",price:"По расходам"};
const applyTheme=()=>{
  const setting=getPref("theme","dark");
  const light=setting==="light" || (setting==="auto" && matchMedia("(prefers-color-scheme: light)").matches);
  document.documentElement.dataset.theme=light?"light":"dark";
  $('meta[name="theme-color"]').content=light?"#f6f5f1":"#101116";
};
applyTheme();
matchMedia("(prefers-color-scheme: light)").addEventListener?.("change",applyTheme);
function statusOf(p){
  const a=p.autopilot||{}, states=STAGES.map(([key])=>p.status?.[key]?.state||"todo");
  const done=states.filter(v=>v==="done").length;
  const result=(group,text,cta="Открыть проект",dest="now",detail="")=>({group,text,cta,dest,detail,done,states});
  if(a.state==="running" || p.running?.length || (states.includes("running")&&!["waiting","error","stopped"].includes(a.state)))
    return result("active",STAGES[states.indexOf("running")]?.[1]||"В работе","Ход работы","now",a.msg);
  if(a.retry_at && !["done","waiting"].includes(a.state)) return result("active","Ждёт повтора","Ход работы","now",a.msg);
  if(a.state==="waiting"){
    const next={
      script:["Сценарий","Прочитать","script"],facts:["Проверка фактов","Сверить факты","script"],
      images:["Кадры","Проверить кадры","frames"],frames:["Ошибка в кадре","Открыть кадры","frames"],
      money:["Бюджет","Проверить лимит","now"]
    };
    const [name,cta,dest]=next[a.need]||["Нужно решение","Проверить","now"];
    return result("review",name,cta,dest,cap(a.msg).replace(/^ждёт вас:\s*/i,""));
  }
  if(a.state==="error" || states.includes("error")){
    const err=STAGES[states.indexOf("error")];
    return result("review",err?"Сбой · "+err[1]:"Сбой","Разобраться","now",p.status?.[err?.[0]]?.msg||a.msg);
  }
  if(a.state==="stopped") return result("draft","Пауза","Продолжить");
  const complete=states[6]==="done" && (p.status.montage.t||0)>=Math.max(...Object.values(p.status).filter(x=>x.state==="waiting").map(x=>x.t||0));
  if(complete||a.state==="done")return result("ready","Готово","Смотреть","video");
  if(states.includes("waiting")){
    const [key,t]=STAGES[states.indexOf("waiting")];
    return result("review",t,"Проверить","now",p.status[key].msg);
  }

  return result("draft",done?"Не завершён":"Черновик","Продолжить");
}
const progressBar=(s)=>`<span class="bar" aria-hidden="true">${s.states.map(v=>`<i class="${esc(v)}"></i>`).join("")}</span>`;
function empty(title,description,action=""){
  return `<section class="empty"><b>${esc(title)}</b><p class="mute">${esc(description)}</p>${action}</section>`;
}
function tabs(page) {
  const nav=$("#tabs"), count=(LIST||[]).filter(p=>statusOf(p).group==="review").length;
  nav.hidden=false;
  nav.setAttribute("aria-label","Студия");
  nav.innerHTML=[["projects","Проекты"],["tasks","Задачи"],["new","Новый ролик"],["clips","Клипы"],["costs","Расходы"]].map(([k,t])=>
    k==="new"?`<button class="create" aria-label="${t}" data-do="new"><span>${icon("new")}</span></button>`:
    `<button data-do="section" data-v="${k}" ${k===page?'aria-current="page"':""}>${icon(k)}${t}${k==="tasks"&&count?`<sup>${count}</sup>`:""}</button>`).join("");
}
const previewURL=(pid,key,t)=>`/api/projects/${pid}/preview/${key}.png?t=${Math.floor(t||0)}`;
function poster(p){
  const tone=parseInt(p.id,16)%tones.length;
  const img=p.status?.images?.state==="done";
  return `<span class="poster" style="background-image:url('${landscape(tone)}')">${img?`<img loading="lazy" decoding="async" alt="" src="${previewURL(p.id,"001",p.status.images.t||p.updated)}">`:""}</span>`;
}
document.addEventListener("error",e=>{
  if(e.target.matches?.(".poster img")) e.target.remove();
},true);
function sortedFilms(){
  const priority=p=>["review","active","draft","ready"].indexOf(statusOf(p).group);
  return LIST.slice().sort((a,b)=>{
    if(listOrder==="name")return a.name.localeCompare(b.name,"ru",{numeric:true});
    if(listOrder==="price")return (b.spent_usd||0)-(a.spent_usd||0);
    if(listOrder==="priority"){
      const diff=Number(pins.has(b.id))-Number(pins.has(a.id)) || priority(a)-priority(b);
      if(diff)return diff;
    }
    return (b.updated||0)-(a.updated||0);
  });
}
function filmCard(p){
  const s=statusOf(p), pinned=pins.has(p.id);
  return `<article class="film" data-id="${p.id}" data-group="${s.group}">
    <button class="cardOpen" data-do="open" data-v="${p.id}">
      ${poster(p)}<span class="cardBody"><b>${esc(p.name)}</b>
      <span class="meta"><span class="signal ${s.group}">${esc(s.text)}</span><span>${s.done}/7</span></span>
      ${progressBar(s)}</span>
    </button>${tool(pinned?"pin":"more","Действия с роликом "+p.name,"actions",p.id)}</article>`;
}
function filterFilms(){
  const query=listQuery.trim().toLocaleLowerCase("ru");
  let visible=0;
  const rows=new Map(LIST.map(p=>[p.id,p]));
  for(const row of document.querySelectorAll(".film")){
    const p=rows.get(row.dataset.id);
    row.hidden=(listFilter==="pinned"?!pins.has(p.id):listFilter!=="all"&&row.dataset.group!==listFilter)
      || ![p.name,p.query].join(" ").toLocaleLowerCase("ru").includes(query);
    if(!row.hidden) visible++;
  }
  $("#emptySearch").hidden=!!visible || !LIST.length;
  $("#found").textContent=visible;
  for(const b of document.querySelectorAll(".filters button")) b.setAttribute("aria-pressed",String(b.dataset.v===listFilter));
}
function drawList(){
  const page=route().page||"projects";
  tabs(page);
  $("#head").innerHTML=brand+(page==="projects"?tool(searchOpen?"close":"search",searchOpen?"Закрыть поиск":"Поиск","search"):"")+tool("settings","Настройки","menu");
  if(page==="clips")return drawQueue(queueData);
  if(page==="costs")return drawCosts();
  if(page==="tasks")return drawTasks();
  const focus=document.activeElement?.id==="filmSearch", pos=focus?document.activeElement.selectionStart:0;
  const films=sortedFilms(), recent=LIST.find(p=>p.id===getPref("last"));
  const lead=films.find(p=>statusOf(p).group==="review")||recent||films[0], next=lead&&statusOf(lead);
  const splash=lead?hero(next.group==="review"?"Нужно решение":recent?"Недавний проект":"В центре внимания",lead.name,
      `<button data-do="open" data-v="${lead.id}/${next.dest}">${next.cta}${icon("arrow")}</button>`):
    hero("Моя студия","Первый ролик",`<button data-do="new">Создать проект ${icon("arrow")}</button>`);
  const counts=Object.fromEntries(Object.keys(groups).map(k=>[k,LIST.filter(p=>k==="all"|| (k==="pinned"?pins.has(p.id):statusOf(p).group===k)).length]));
  const offset=$(".filters")?.scrollLeft??filterOffset;
  $("#main").innerHTML=`${searchOpen?`<div class="searchBox">${icon("search")}<input type="search" id="filmSearch" autocomplete="off" placeholder="Название или тема" aria-label="Найти проект" value="${esc(listQuery)}"></div>`:splash}
  <button class="resumeFilm" id="resumeFilm" data-do="new" ${pendingFilm()?"":"hidden"}>${icon("edit")}Продолжить черновик ${icon("right")}</button>
  <div class="lineTitle"><h2>Проекты <small id="found"></small></h2>
  ${tool("sort","Сортировка","sort") }${tool(layout==="grid"?"list":"grid",layout==="grid"?"Список":"Сетка","layout")}</div>
  <div class="filters">${Object.entries(groups).filter(([k])=>counts[k]||k==="all"||k===listFilter).map(([k,t])=>`<button data-do="listFilter" data-v="${k}">${k==="pinned"?icon("pin"):""}${t} ${k==="all"?"":`<span>${counts[k]}</span>`}</button>`).join("")}</div>
  <div class="library ${layout==="grid"?"grid":""}">${films.map(filmCard).join("")}</div>
  ${films.length?"":empty("С чего начать?","Введите тему или добавьте ссылку на YouTube. Генерация запустится только по вашей команде.",`<button class="quiet" data-do="ideas">${icon("tune")}Найти идею</button>`)}
  <p id="emptySearch" hidden>Нет совпадений. <button class="text" data-do="resetList">Сбросить</button></p>`;
  filterFilms();
  const strip=$(".filters");
  strip.scrollLeft=offset;
  strip.onscroll=()=>{if(strip.isConnected)filterOffset=strip.scrollLeft};
  if(focus && searchOpen){$("#filmSearch").focus({preventScroll:true});$("#filmSearch").setSelectionRange(pos,pos)}
}
function drawTasks(){
  const needs=LIST.filter(p=>statusOf(p).group==="review"), active=LIST.filter(p=>statusOf(p).group==="active");
  const card=p=>{
    const s=statusOf(p);
    return `<article class="panel"><div class="meta"><span class="signal ${s.group}">${esc(s.text)}</span>${toTime(p.updated)}</div>
      <h3>${esc(p.name)}</h3>${s.detail?`<p class="mute">${esc(s.detail)}</p>`:""}${progressBar(s)}
      <button class="text" data-do="open" data-v="${p.id}/${s.dest}">${s.cta} ${icon("arrow")}</button></article>`;
  };
  $("#main").innerHTML=hero("Задачи",needs.length?plural(needs.length,"решение","решения","решений"):"Всё проверено",
    `<span>В работе · ${active.length}</span>`,1)+
    (needs.length?`<h2>Нужно проверить</h2><div class="cards">${needs.map(card).join("")}</div>`:"")+
    (active.length?`<h2>Сейчас в работе</h2><div class="cards">${active.map(card).join("")}</div>`:"")+
    (!needs.length&&!active.length?empty("Открытых задач нет","Здесь появятся запросы на согласование, ошибки и активные проекты.",`<button class="quiet" data-do="new">Новый ролик</button>`):"");
}
function actions(id){
  const p=LIST.find(x=>x.id===id);
  if(!p)return;
  const s=statusOf(p);
  sheet(`<h2>${esc(p.name)}</h2><p class="mute">${toTime(p.updated)} · ${usd(p.spent_usd)} · Этапов готово ${s.done}/7</p>
  <div class="options">${[["pin",pins.has(id)?"Открепить":"Закрепить наверху","pin",id],["tasks",s.cta,"open",id+"/"+s.dest],
  ["image","Раскадровка","open",id+"/frames"],["tune","Сценарий","open",id+"/script"],["copy","Новый по этой теме","similar",id]].map(([k,t,a,v])=>
  `<button type="button" data-do="${a}" data-v="${v}">${icon(k)}${t}</button>`).join("")}</div>
  <button class="wide quiet" type="submit">Закрыть</button>`,()=>{});
}
function sortSheet(){
  sheet(`<h2>Сортировка</h2>${Object.entries(orders).map(([k,t])=>`<label class="check"><input type="radio" name="order" value="${k}" ${listOrder===k?"checked":""}>${t}</label>`).join("")}
  <p class="mute">В режиме «Сначала важные» закреплённые ролики всегда сверху.</p>${foot("Применить")}`,f=>{
    listOrder=f.get("order"); pref("order",listOrder); drawList();
  });
}
function drawCosts(){
  const total=LIST.reduce((s,p)=>s+(p.spent_usd||0),0);
  const sorted=LIST.slice().sort((a,b)=>b.spent_usd-a.spent_usd);
  $("#main").innerHTML=hero("Расходы по журналу","≈ "+usd(total),`<span>${plural(LIST.length,"проект","проекта","проектов")}</span>`,3)+
    `<h2>По проектам</h2><p class="mute">Оценка по последним 400 операциям каждого проекта. Нажмите на название для разбивки по этапам.</p>
    <div class="panel">${sorted.map(p=>`<button class="expense" data-do="ledger" data-v="${p.id}"><span class="meta"><b>${esc(p.name)}</b>${usd(p.spent_usd)}</span><progress aria-label="Доля расходов" value="${p.spent_usd||0}" max="${total||1}"></progress></button>`).join("")||"Пока нет расходов"}</div>`;
}
async function ledger(id){
  const mine=seq,p=await api("projects/"+id);
  if(mine!==seq)return;
  const byKind=new Map();
  for(const c of p.costs||[])byKind.set(c.kind,(byKind.get(c.kind)||0)+(c.usd||0));
  const max=p.auto?.max_usd;
  sheet(`<h2>${esc(p.name)}</h2><p>По журналу ≈ ${usd(p.spent_usd)}</p>
    ${max!=null?`<p class="mute">Порог автопилота для новых кадров · ${usd(max)}</p>`:""}
    ${[...byKind].sort((a,b)=>b[1]-a[1]).map(([name,value])=>`<div class="stat"><b>${esc(cap(name))}</b><span>${usd(value)}</span></div>`).join("")||"Записей пока нет"}
    <p class="mute">Провайдеры без указанной цены могут отображаться с нулевой суммой.</p>
    <div class="row"><button class="quiet" type="submit">Закрыть</button><button type="button" data-do="open" data-v="${id}">К проекту</button></div>`,()=>{});
}



/* Очередь: ручные действия, только после выбора пользователем. */
let clipMode="scene", sourceFeed=null, feedIndex=0, ideaGenre="history", requestedKey="";
function drawQueue(q) {
  const films=q.films.slice().sort((a,b)=>Number(b.on)-Number(a.on));
  const line=q.line||[], blocked=films.flatMap(f=>f.bad.map(c=>({...c,project:f.id,film:f.name})));
  const filter=[["scene","Сцены",line.length],["films","Проекты",films.length],["bad","Проверить",blocked.length]];
  const rows=clipMode==="bad"?blocked:line;
  $("#main").innerHTML=hero("Очередь клипов",plural(q.left,"план","плана","планов"),
    `<span>Сегодня готово · ${q.today}</span>`,2)+
  `<div class="filters">${filter.map(([k,t,n])=>`<button data-do="clipMode" data-v="${k}" aria-pressed="${clipMode===k}">${t} <span>${n}</span></button>`).join("")}</div>
  ${clipMode==="films"?films.map(f=>`<article class="panel"><div class="meta"><span class="signal ${f.on?"active":"draft"}">${f.on?"В очереди · "+f.left:"Вне очереди"}</span>${f.have} / ${f.total}</div>
    <h3>${esc(f.name)}</h3><progress aria-label="Готовые клипы" value="${f.have}" max="${Math.max(1,f.total,f.have)}"></progress>
    <div class="row"><button class="quiet" data-do="open" data-v="${f.id}/frames">Кадры</button><button class="quiet" data-do="toggleFilm" data-v="${f.id}">${f.on?"На паузу":"В очередь"}</button></div></article>`).join("")||empty("Проектов пока нет","Здесь появятся ролики со сценарием."):
    rows.length?`<div class="cards">${rows.map((c,i)=>`<article class="panel queue"><div class="meta">${esc(c.film)}</div><div class="queueRow"><img loading="lazy" alt="" src="${previewURL(c.project,c.key,Math.floor(q.now/3600))}"><div><b>Сцена ${c.n} · план ${c.s||c.key.split("_")[1]||1}</b>
    <p class="mute">${esc(c.by?"В работе · "+c.by:c.why)}</p></div></div>
    <div class="row"><button class="quiet" data-do="toFrame" data-v="${c.project}/${c.key}">К кадру</button>${clipMode==="bad"?`<button data-do="requeue" data-v="${i}">Вернуть</button>`:`<button class="quiet" data-do="prompt" data-v="${i}">Промпт</button>`}</div></article>`).join("")}</div>`:
    empty(clipMode==="bad"?"Ошибок нет":"Очередь пуста",clipMode==="bad"?"Здесь будут пропущенные планы и неудачные попытки.":"Откройте проекты, чтобы выбрать ролики для анимации.",`<button class="quiet" data-do="clipMode" data-v="films">К проектам</button>`)}`;
}
const queueOps={
  clipMode:v=>{clipMode=v;drawQueue(queueData)},
  prompt:i=>{
    const c=queueData.line[i];
    sheet(`<h2>Сцена ${c.n} · план ${c.s}</h2><p class="mute">${esc(c.film)}</p>
      <label>Промпт для анимации<textarea id="flow" readonly rows="6">${esc(c.prompt)}</textarea></label>
      <p class="mute">Имя файла · ${esc(c.save_as)}</p>
      <div class="row"><button type="button" class="quiet" data-do="toFrame" data-v="${c.project}/${c.key}">К кадру</button><button type="submit">Скопировать</button></div>`,()=>copy($("#flow")));
  },
  toggleFilm:id=>{
    const f=queueData.films.find(x=>x.id===id);
    ask(f.on?"Приостановить клипы?":"Добавить в очередь?",`«${esc(f.name)}» ${f.on?"перестанет выдавать новые задания. Готовые клипы сохранятся.":"будет доступен для обработки. Очередь сама не запускает генерацию."}`,f.on?"На паузу":"Добавить",async()=>{
      await api("clip-queue/"+id,"PUT",{on:!f.on});await load();toast("Очередь обновлена");
    });
  },
  requeue:i=>{
    const c=queueData.films.slice().sort((a,b)=>Number(b.on)-Number(a.on)).flatMap(f=>f.bad.map(x=>({...x,project:f.id})))[i];
    ask("Вернуть план?","Отметки об ошибке или пропуске будут сняты. Для выдачи задания проект должен быть включён в очередь.","Вернуть",async()=>{
      await api(`clip-queue/${c.project}/${c.key}`,"POST",{what:"back"}); await load();toast("Отметка снята");
    });
  },
  toFrame:v=>{
    const [id,key]=v.split("/");
    requestedKey=key;frameFilter="all";openProject(id+"/frames");
  }
};

/* Идеи выдаёт уже подключённая лента студии. Не запрашиваем её при открытии программы. */
function ideas(){
  sheet(`<h2>Идеи для ролика</h2><p class="mute">Посмотрите, какие темы набирают просмотры. Выбор образца откроет форму нового ролика.</p>
    <label>Направление<select name="genre">${Object.entries(CFG.genres||{history:"История"}).map(([k,v])=>`<option value="${esc(k)}" ${ideaGenre===k?"selected":""}>${esc(v)}</option>`).join("")}</select></label>
    <button type="submit" class="wide">Показать идеи</button>
    <p class="mute">Загрузка использует квоту YouTube, если в студии нет свежей подборки.</p><div id="ideas" aria-live="polite"></div>
    <button type="button" class="text" data-do="new">Назад к созданию</button>`,async f=>{
      const box=$("#ideas");ideaGenre=f.get("genre");
      box.innerHTML='<p class="mute">Собираю подборку…</p>';
      try{
        const data=await api("feed?genre="+encodeURIComponent(ideaGenre));
        if(!box.isConnected)return false;
        sourceFeed=data;feedIndex=0;moreIdeas();
      } catch(e){box.textContent="";throw e}
      return false;
    });
}
function moreIdeas(){
  feedIndex+=5;
  const box=$("#ideas"), items=sourceFeed.items;
  box.innerHTML=(sourceFeed.warning?`<p class="mute">${esc(sourceFeed.warning)}</p>`:"")+
    (items.slice(0,feedIndex).map((v,i)=>`<article class="panel"><div class="meta">${esc(v.channel)} · ${Number(v.views||0).toLocaleString("ru-RU")} просмотров</div>
    <h3>${esc(v.title)}</h3><p class="mute">${esc(v.hooks?.[0])}</p><div class="row">
    ${/^https:\/\/(www\.)?youtube\.com\//.test(v.url)?`<a class="btn quiet" href="${esc(v.url)}" target="_blank" rel="noopener noreferrer">YouTube</a>`:""}
    <button type="button" data-do="inspire" data-v="${i}">Взять за основу</button></div></article>`).join("")||"Пока нет подходящих роликов.")+
    (items.length>feedIndex?`<button type="button" class="wide quiet" data-do="moreIdeas">Ещё идеи</button>`:"");
}

/* Незавершённый ввод живёт только в этой вкладке, до выхода или перезагрузки. */
const freshDraft=()=>({name:"",query:"",url:"",genre:"history",mode:"topic"});
let draft=freshDraft(), editDraft=draft, filterOffset=0, returnCard=null;
const scriptNotes = new Map();
const pendingFilm=()=>!![draft.name,draft.query,draft.url].some(v=>v.trim());
function draftIndicator(){
  const button=$("#resumeFilm");
  if(button)button.hidden=!pendingFilm();
}
function newFilm(url="", title="", query="", genre="history"){
  // Ссылка «Поделиться» и подборка идей не затирают недописанный проект.
  const separate=!!(url||title||query);
  editDraft=separate?{name:title.slice(0,120),url,query:query.slice(0,200),genre,mode:url?"url":"topic"}:draft;
  const active=editDraft;
  sheet(`<h2>Новый ролик</h2>
    <div class="seg"><button type="button" data-do="creation" data-v="topic">По теме</button><button type="button" data-do="creation" data-v="url">По ссылке</button></div>
    <label id="urlRow">Образец на YouTube<input name="url" inputmode="url" placeholder="https://youtu.be/…" value="${esc(active.url)}"></label>
    <label>Название проекта<input name="name" maxlength="120" value="${esc(active.name)}" placeholder="Путь караванов"></label>
    <label id="queryRow">Поисковый запрос, если отличается<input name="query" maxlength="200" placeholder="По умолчанию как название" value="${esc(active.query)}"></label>
    <div class="formTools"><button type="button" class="text" data-do="ideas">${icon("tune")}Найти идею</button>
    <button type="button" class="text" data-do="discardFilm">Очистить</button></div>
    <p class="mute">После создания можно вставить свой сценарий или запустить автопилот.</p>
    ${separate?"":'<p class="mute">При закрытии формы черновик останется до перезагрузки или выхода.</p>'}
    ${foot("Создать")}`,async f=>{
    const byLink=active.mode==="url";
    const link=f.get("url").trim(),name=f.get("name").trim(),query=f.get("query").trim()||name;
    if(byLink?!/^https?:\/\/(www\.|m\.)?(youtube\.com|youtu\.be)\//i.test(link):!name){
      toast(byLink?"Вставьте ссылку на YouTube":"Введите название проекта");return false;
    }
    const mine=seq;
    const p=byLink?await api("take","POST",{url:link,title:name,genre:active.genre}):await api("projects","POST",{name,query});
    if(mine!==seq)return;
    if(!separate)draft=freshDraft();
    editDraft=draft;listFilter="all";listQuery="";searchOpen=false;filterOffset=0;
    $("#sheet").close();openProject(p.id);
  });
  creation(active.mode);
}
function discardFilm(){
  const form=$("#sheet form");
  Object.assign(editDraft,freshDraft());
  for(const k of ["url","name","query"])form.elements[k].value="";
  creation("topic");draftIndicator();form.elements.name.focus();
}
function creation(v){
  editDraft.mode=v;
  $("#urlRow").hidden=v!=="url";$("#queryRow").hidden=v==="url";
  for(const b of document.querySelectorAll('[data-do="creation"]'))b.setAttribute("aria-pressed",String(v===b.dataset.v));
}

/* Вставка текста не вызывает модель. Не изменяем уже существующий сценарий. */
function splitScenes(text){
  return text.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
}
function importText(){
  if(!P || P.script || busy())return toast("Откройте проект без сценария и активных задач");
  const pid=P.id, memo=scriptNotes.get(pid)||{};
  sheet(`<h2>Свой сценарий</h2>
    <p class="mute">Вставьте текст диктора на английском. Каждая непустая строка станет сценой. У новой сцены будет один план.</p>
    <label>Реплики<textarea id="sceneText" name="lines" rows="7" required placeholder="The sun rises above the mountains.&#10;A caravan heads into the valley.">${esc(memo.text||"")}</textarea></label>
    <div class="formTools"><button class="text" type="button" id="sentences">Разбить по фразам</button>
    <button class="text" type="button" id="undoBreak" hidden>Отменить</button></div>
    <div class="note" id="duration" role="status"></div>
    <details class="translation" ${memo.trans?"open":""}><summary>Добавить свой перевод</summary>
    <label>Язык перевода<select name="locale">${Object.entries(CFG.voices).filter(([k])=>k!=="en").map(([k,t])=>`<option value="${esc(k)}" ${k===(memo.locale||"ru")?"selected":""}>${esc(t)}</option>`).join("")}</select></label>
    <label>Одна строка на каждую английскую реплику<textarea name="trans" rows="4">${esc(memo.trans)}</textarea></label>
    <p class="mute">Готовые переводы студия использует при озвучке выбранного языка.</p></details>
    <p class="mute">Сценарий сохранится без генерации. Вкладка «Кадры» позволит добавить свои фото, видео и голос.</p>
    ${foot("Добавить сцены")}`,async f=>{
    const lines=splitScenes(f.get("lines"));
    if(!lines.length)throw Error("Введите хотя бы одну реплику");
    if(lines.length>999)throw Error("В одном проекте до 999 сцен");
    if(lines.some(s=>s.length>1000))throw Error("Разделите реплики длиннее 1000 символов на несколько сцен");
    const translated=splitScenes(f.get("trans")||""),locale=f.get("locale");
    if(translated.length && translated.length!==lines.length)throw Error("Строк в переводе должно быть столько же, сколько в сценарии");
    if(translated.length && (!locale||translated.some(t=>t.length>1000)))throw Error("Проверьте язык и длину перевода. До 1000 символов на строку.");
    if(translated.length && lines.some((t,i)=>translated[lines.indexOf(t)]!==translated[i]))throw Error("У одинаковых реплик должны совпадать переводы");
    const fresh=await api("projects/"+pid);
    if(P?.id!==pid||fresh.script||fresh.running?.length||fresh.autopilot?.state==="running")throw Error("Проект уже изменился. Скопируйте текст и проверьте проект.");
    const script={title:fresh.name,scenes:lines.map((narration,i)=>({narration,...(translated.length?{["narration_"+locale]:translated[i]}:{}),image_prompt:narration,motion_prompt:"Slow cinematic camera movement, natural light."}))};
    await api(`projects/${pid}/script/import`,"POST",{script});
    scriptNotes.delete(pid);
    if(P?.id===pid){await load();if(P?.id===pid && tab!=="script")go("script")}
  });
  const field=$("#sceneText"), undo=$("#undoBreak");
  let before="";
  function summary(){
    const scenes=splitScenes(field.value), long=scenes.filter(l=>narrationTime(l)>14).length;
    const {trans,locale}=field.form.elements;
    if(scenes.length||trans.value)scriptNotes.set(pid,{text:field.value,trans:trans.value,locale:locale.value});else scriptNotes.delete(pid);
    const sec=narrationTime(scenes.join(" "));
    $("#duration").textContent=`${plural(scenes.length,"сцена","сцены","сцен")} · ≈ ${Math.floor(sec/60)}:${lz(sec%60)} при 150 словах/мин${long?" · Длинных реплик: "+long:""}`;
  }
  field.form.elements.trans.oninput=field.form.elements.locale.onchange=summary;
  field.oninput=()=>{undo.hidden=true;summary()};
  $("#sentences").onclick=()=>{
    if(!field.value.trim())return;
    before=field.value;
    const split=typeof Intl.Segmenter==="function"?new Intl.Segmenter("en",{granularity:"sentence"}):null;
    field.value=splitScenes(before).flatMap(s=>split?Array.from(split.segment(s),x=>x.segment.trim()):s.split(/(?<=[.?!])\s+/)).join("\n");
    undo.hidden=field.value===before;summary();
  };
  undo.onclick=()=>{field.value=before;undo.hidden=true;summary()};
  summary();
}

function materialsButton(){
  return `<button class="wide quiet addSource" data-do="materials" ${busy()?"disabled":""}>${icon("new")}Свои кадры и голос</button>`;
}
function materials(k){
  if(busy()||!P.script)return;
  const pid=P.id, shots=allShots();
  const target=shots.find(h=>h.key===k)||shots.find(h=>!clipOf(h.key)&&!hasImage(h.key))||shots[0];
  const options=shots.map(h=>`<option value="${h.key}" ${target===h?"selected":""}>${shotName(h)}${clipOf(h.key)?" · клип":hasImage(h.key)?" · кадр":""}</option>`).join("");
  sheet(`<h2>Свои материалы</h2><label>Куда добавить<select name="plan">${options}</select></label>
    <p id="lineNote" class="note"></p>
    <label>Фото или клип для этого плана<input type="file" name="visual" accept="video/mp4,video/quicktime,video/webm,image/png,image/jpeg,image/webp"></label>
    <label>Запись голоса для всей сцены<input type="file" name="speech" accept=".mp3,.wav,.m4a,.flac"></label>
    <label id="speechLang" hidden>Язык записи<select name="language">${Object.entries(CFG.voices).map(([l,t])=>`<option value="${esc(l)}">${esc(t)}</option>`).join("")}</select></label>
    <audio id="listen" controls hidden></audio>
    <p class="mute" id="changeNote"></p>
    <div id="transfer" role="status" hidden><progress max="100"></progress><p></p></div>
    ${foot("Загрузить")}`,async form=>{
      const h=shots.find(t=>t.key===form.get("plan")), pic=form.get("visual"), audio=form.get("speech"), lang=form.get("language");
      if(!pic.name&&!audio.name)throw Error("Выберите файл");
      const data=new FormData();
      if(pic.name){
        const ext=EXT[pic.type]||pic.name.match(/\.(mp4|mov|webm|png|jpe?g|webp)$/i)?.[0]?.toLowerCase();
        if(!ext)throw Error("Фото в PNG, JPG или WebP. Видео в MP4, MOV или WebM.");
        data.append("files",pic,`scene-${h.key.replace("_","-")}${ext}`);
      }
      if(audio.name){
        const ext=audio.name.match(/\.(wav|mp3|m4a|flac)$/i)?.[0]?.toLowerCase();
        if(!ext)throw Error("Нужен звук в WAV, MP3, M4A или FLAC");
        data.append("files",audio,`voice-${lang}-${pad(h.n)}${ext}`);
      }
      const fresh=await api("projects/"+pid);
      if(P?.id!==pid||fresh.running?.length||fresh.autopilot?.state==="running"||JSON.stringify(fresh.script)!==baseline)
        throw Error("Проект изменился или занят. Откройте сцену заново.");
      const area=$("#transfer");area.hidden=false;
      const progress=area.querySelector("progress"), status=area.querySelector("p");
      const result=await sendMaterials(pid,data,n=>{
        progress.value=n;status.textContent=n<100?`Загрузка · ${n}%`:"Студия проверяет файлы…";
      });
      if(P?.id!==pid)return;
      frameFilter="all";await load();
      if(result.skipped?.length){
        area.hidden=false;
        status.textContent=`Загружено: ${result.placed?.length||0}. Пропущено: ${result.skipped.join(", ")}`;
        if(result.placed?.some(x=>x.file.startsWith("scene-")))fields.visual.value="";
        if(result.placed?.some(x=>x.file.startsWith("voice-")))fields.speech.value="";
        return false;
      }
      toast(`Сцена ${h.n} · загружено файлов: ${result.placed?.length||0}`);
    });
  const fields=$("#sheet form").elements, baseline=JSON.stringify(P.script), player=$("#listen");
  let objectURL="";
  function cleanup(){
    player.pause();player.removeAttribute("src");player.hidden=true;
    if(objectURL)URL.revokeObjectURL(objectURL);objectURL="";
  }
  $("#sheet").addEventListener("close",cleanup,{once:true});
  function describe(){
    const h=shots.find(x=>x.key===fields.plan.value);
    $("#lineNote").textContent=h.text;
    $("#speechLang").hidden=!fields.speech.files.length;
    $("#changeNote").textContent="Новый файл заменит прежний того же типа. Клип имеет приоритет над изображением. Для записи не на английском нужен перевод реплики в проекте.";
    $("#transfer").hidden=true;
  }
  fields.speech.onchange=()=>{
    cleanup();const f=fields.speech.files[0];
    if(f){objectURL=URL.createObjectURL(f);player.src=objectURL;player.hidden=false}
    describe();
  };
  fields.plan.onchange=fields.visual.onchange=describe;describe();
}
function sendMaterials(pid,data,progress){
  return new Promise((resolve,reject)=>{
    const req=new XMLHttpRequest();
    req.open("POST",`/api/projects/${pid}/media`);
    req.setRequestHeader("X-Studio-App","1");
    req.responseType="json";
    req.upload.onprogress=e=>{if(e.lengthComputable)progress(Math.round(e.loaded/e.total*100))};
    req.onerror=()=>reject(Error("Связь прервалась. Проверьте план перед повтором."));
    req.onload=()=>{
      if(req.status===401)return reject(new Locked());
      if(req.status!==200||!Array.isArray(req.response?.placed))return reject(Error(req.response?.detail||"Ошибка загрузки"));
      resolve(req.response);
    };
    req.send(data);
  });
}

/* По запросу пользователя, без копирования ключей и трассировок в интерфейс. */
async function studioHealth(){
  const mine=seq, source=$("#sheet form");
  const [state,report]=await Promise.all([fetch("/healthz",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("Сервер недоступен");return r.json()}),api("journal?limit=12")]);
  if(mine!==seq||!source.isConnected||!$("#sheet").open)return;
  const h=report.health, rows=report.rows.filter(x=>x.level==="error"||x.level==="warn");
  const when=t=>new Date(t*1000).toLocaleString("ru-RU",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
  const stat=(label,value)=>`<div class="stat"><b>${esc(label)}</b><span>${esc(value)}</span></div>`;
  sheet(`<h2>Состояние студии</h2>
    <div class="meta"><span class="signal ${state.ok?"ready":"review"}">${state.ok?"Сервер на связи":"Нужно проверить"}</span>${when(report.now)}</div>
    ${stat("Сервер",state.version)}${stat("Активные задачи",state.active_jobs)}
    ${stat("Память студии",h.studio+" МБ"+(h.limit?" из "+h.limit+" МБ":""))}
    ${h.limit?`<progress aria-label="Память" max="${Number(h.limit)}" value="${Number(h.studio)}"></progress>`:""}
    ${stat("Доступно на сервере",h.free+" МБ")}
    ${stat("Поиск адресов DNS",h.dns==null?"Пока нет данных":h.dns?"Работает":"Ошибка")}
    ${stat("Запуск",when(h.began))}
    <h3>Последние замечания</h3>
    ${rows.map(x=>`<article class="incident"><div class="meta">${esc(x.src)} · ${when(x.last)}</div><b>${esc(x.who)}</b><p>${esc(x.tip||"Проверьте журнал в полной версии.")}</p>
      ${/^[a-f0-9]{8}$/.test(x.pid)?`<button type="button" class="text" data-do="open" data-v="${x.pid}">К проекту ${icon("arrow")}</button>`:""}</article>`).join("")||'<p class="mute">В последних 12 записях нет ошибок и предупреждений.</p>'}
    <div class="row"><button type="button" class="quiet" data-do="studioHealth">Обновить</button><button type="submit">Готово</button></div>`,()=>{});
}

const LOOKS={
  film:["Кино","Движение камеры, мягкая музыка и звук сцены",{motion:true,look:true,score:true,subs:false,cards:true,score_vol:.23,ambience:.3}],
  report:["Репортаж","Голос и звуки места, без генерации музыки",{motion:false,look:false,score:false,subs:false,cards:false,ambience:.45}],
  lesson:["Разбор","Главы и субтитры прямо в кадре",{motion:false,look:true,score:true,subs:true,cards:true,score_vol:.12,ambience:.06}]
};
const lookFlags={titles:"Заголовки и титры",cards:"Заставки глав",subs:"Вшить субтитры",motion:"Оживлять статичные кадры",look:"Цветокоррекция и зерно",cta:"Призыв подписаться",score:"Собственная музыка студии"};
const narrationTime=s=>Math.ceil(String(s||"").trim().split(/\s+/).filter(Boolean).length/2.5);
function lookSheet(){
  const pid=P.id, original={...P.look};
  const range=(k,t,min)=>`<label><span class="meta">${t}<output for="${k}"></output></span>
    <input id="${k}" name="${k}" type="range" min="${min}" max="100" value="${Math.round(original[k]*100)}"></label>`;
  sheet(`<h2>Стиль монтажа</h2><p class="mute">Выберите основу или настройте всё вручную. Настройки применятся при следующем монтаже.</p>
    <div class="looks">${Object.entries(LOOKS).map(([k,[t,desc]],i)=>`<button type="button" data-do="preset" data-v="${k}" aria-pressed="false"><img alt="" src="${landscape([0,1,3][i],true)}"><b>${t}</b></button>`).join("")}</div>
    <p id="lookHint" class="mute" aria-live="polite">Текущие настройки проекта</p>
    <div id="ending" class="note"></div>
    <h3>Изображение</h3>
    ${Object.entries(lookFlags).map(([k,t])=>`${k==="score"?"<h3>Звук</h3>":""}<label class="check switch">${t}<input type="checkbox" name="${k}" ${original[k]?"checked":""}></label>`).join("")}
    ${range("score_vol","Музыка студии",5)}${range("ambience","Звук клипов",0)}
    <p class="mute">Если загружен свой трек, его настройки имеют приоритет.</p>
    <label>Финальные титры<textarea name="credits" rows="3" maxlength="400" placeholder="Автор, команда, благодарности">${esc(original.credits)}</textarea></label>
    ${foot("Сохранить")}`,async f=>{
      const body={...original,credits:f.get("credits"),score_vol:Number(f.get("score_vol"))/100,ambience:Number(f.get("ambience"))/100};
      for(const k of Object.keys(lookFlags))body[k]=f.has(k);
      const fresh=await api("projects/"+pid);
      if(fresh.running?.length||fresh.autopilot?.state==="running")throw Error("Дождитесь завершения текущей работы");
      if(Object.keys(original).some(k=>fresh.look[k]!==original[k]))throw Error("Настройки уже изменились. Откройте стиль заново.");
      await api(`projects/${pid}/look`,"PUT",body);
      await load();toast("Стиль сохранён для следующего монтажа");
    });
  syncLevels();
}
function outroSeconds(look){return look?.titles?(look.cta?14:6):0}
function syncLevels(){
  const fields=$("#sheet form").elements;
  const sec=outroSeconds({titles:fields.titles.checked,cta:fields.cta.checked});
  $("#ending").innerHTML=sec?`Финальная заставка добавит <b>${sec} сек.</b>${fields.credits.value.trim()?"":" В стандартных титрах указано использование ИИ."}
    <button type="button" class="text" data-do="noOutro">Отключить заголовки и титры</button>`:"Без заголовков и финальной заставки.";
  for(const el of document.querySelectorAll('#sheet [type="range"]'))$("#sheet output[for="+el.id+"]").value=el.value+"%";
}
function preset(key){
  const [,text,values]=LOOKS[key];
  const fields=$("#sheet form").elements;
  for(const [k,val] of Object.entries(values)){
    if(typeof val==="boolean")fields[k].checked=val;else fields[k].value=Math.round(val*100);
  }
  syncLevels();$("#lookHint").textContent=text;
  for(const b of document.querySelectorAll(".looks button"))b.setAttribute("aria-pressed",String(b.dataset.v===key));
}
function projectTools(){
  const s=statusOf(P), dis=busy()?"disabled":"";
  return `<div class="projectStrip"><div class="meta"><b>Производство</b><span>${s.done} из 7</span></div>${progressBar(s)}</div>
    <div class="toolPair"><button class="quiet" data-do="look" ${dis}>${icon("tune")}Стиль монтажа</button><button class="quiet" data-do="check">${icon("tasks")}Проверка</button></div>`;
}
function readyCheck(){
  const l=tubeLang()||P.auto?.langs?.[0]||"en", s=P.script, bad=P.fact_problems?.length||0;
  const stale=P.stale_shots?.length||0, flags=badFrames().length, voice=P.stale_voice?.[l]?.length||0;
  const emptyShots=(s?.scenes||[]).filter(c=>!c.map && !shotsOf(c).some(h=>hasImage(h.key)||clipOf(h.key))).length;
  const checks=[
    ["Сценарий",s?.scenes?.length?"":"Нет сцен","script"],
    ["Факты",!s?"Ждём сценарий":!P.fact_gate?"Проверка выключена":bad?`Замечаний: ${bad}`:"","script"],
    ["Визуальный ряд",!s?"Ждём сценарий":emptyShots?`Без кадров или клипов: ${emptyShots}`:[stale?`Устарело планов: ${stale}`:"",flags?`Замечаний: ${flags}`:""].filter(Boolean).join(" · "),"frames"],
    ["Озвучка",voice?`Текст изменился в сценах: ${voice}`:P.audio_langs?.includes(l)?"":"Нет дорожки","now"],
    ["Видео",outLangs().includes(l)?"":"Требуется монтаж","video"],
    ["Субтитры",P.cues?.[l]?"":"Нет разметки","video"],
    ["Обложка",P.covers?.[l]?.items?.length?"":"Не выбрана","video"],
    ["Название",P.pack?.[l]?.titles?.length?"":"Нет вариантов","video"]
  ];
  sheet(`<h2>Перед публикацией</h2><p class="mute">${esc(CFG.voices[l]||l)} · Без замечаний по данным проекта: ${checks.filter(x=>!x[1]).length} из ${checks.length}</p>
    ${checks.map(([title,issue,dest])=>`<button type="button" class="checkLine" data-do="checkGo" data-v="${dest}"><span class="${issue?"attention":"ok"}">${issue?"!":icon("check")}</span><span>${title}${issue?`<small>${esc(issue)}</small>`:""}</span>${icon("right")}</button>`).join("")}
    <p class="mute">Это подсказки по данным проекта. До публикации просмотрите финальный монтаж и проверьте права на материалы.</p>
    <button type="submit" class="wide quiet">Закрыть</button>`,()=>{});
}
function editorHint(){
  const t=$('#sheet textarea[name="t"]');
  if(!t)return;
  let hint=$("#readTime");
  if(!hint){hint=document.createElement("p");hint.className="mute";hint.id="readTime";t.closest("label").after(hint)}
  hint.textContent=`${t.value.length}${t.maxLength>0?"/"+t.maxLength:""} зн. · ~${narrationTime(t.value)} сек. при 150 словах/мин`;
}
function launchHint(){
  const form=$("#sheet form"), f=form.elements;
  const n=+f.shots.value, total=P.script?.scenes?.length;
  const count=total?allShots().length:null;
  $("#launchHint").textContent=total?`Сейчас в сценарии ${count} планов. Доступно кадров: ${P.images.length}.`:
    `До ${n} планов на сцену. При 10 сценах это до ${10*n} кадров${CFG.image_usd?" (≈ "+usd(10*n*CFG.image_usd)+")":""}.`;
  if(f.max)$("#limitHint").textContent=`По журналу ≈ ${usd(P.spent_usd)}. До порога остаётся ${usd(Math.max(0,Number(f.max.value)-P.spent_usd))}. Порог проверяется перед генерацией кадров и не ограничивает все расходы.`;
}
function findScenes(){
  const q=sceneQuery.trim().toLocaleLowerCase("ru");
  let shown=0;
  for(const el of document.querySelectorAll(".scene")){
    el.hidden=!!q&&!el.textContent.toLocaleLowerCase("ru").includes(q)&&el.dataset.n!==q;
    if(!el.hidden)shown++;
  }
  for(const el of document.querySelectorAll(".chapter"))el.hidden=!!q;
  $("#sceneCount").textContent=q?`Найдено сцен: ${shown}`:"";
}
function framesPanel(){
  const all=allShots(), have=all.filter(h=>hasImage(h.key)||clipOf(h.key)), bad=badFrames(), stale=P.stale_shots||[];
  if(!have.length)return P.script?empty("Добавьте первый кадр","Выберите план, прикрепите фото или видео и запись голоса. Можно добавить только один файл.",materialsButton()):empty("Начните со сценария","Затем здесь появятся планы для загрузки.",`<button data-do="tab" data-v="script">К сценарию</button>`);
  const sets={all:have,issues:have.filter(h=>bad.includes(h.key)||stale.includes(h.key)),clip:have.filter(h=>clipOf(h.key)),still:have.filter(h=>!clipOf(h.key))};
  if(!sets[frameFilter]?.length)frameFilter="all";
  const list=sets[frameFilter];
  const grid=getPref("frames","grid")==="grid" && frameFilter!=="issues";
  return `<div class="lineTitle"><h2>Кадры <small>${have.length}/${all.length}</small></h2>${frameFilter==="issues"?"":tool(grid?"list":"grid",grid?"Подробно":"Сетка","frameLayout")}</div>
  <div class="filters">${Object.entries({all:"Все",issues:"Проверить",clip:"Клипы",still:"Без клипа"}).filter(([k])=>sets[k].length).map(([k,t])=>`<button data-do="filter" data-v="${k}" aria-pressed="${k===frameFilter}">${t} <span>${sets[k].length}</span></button>`).join("")}</div>
  ${materialsButton()}<div class="story ${grid?"tiles":""}">${list.map(h=>{
    const k=h.key,flaw=bad.includes(k),clip=clipOf(k),old=stale.includes(k), name=shotName(h),problem=P.frames?.[k]?.problems?.map(q=>q.what).join("; ");
    const controls=`<div class="row">${flaw?`<button class="quiet" data-do="accept" data-v="${k}" ${busy()?"disabled":""}>Кадр годится</button>`:""}<button class="quiet" data-do="redraw" data-v="${k}" ${busy()?"disabled":""}>Перерисовать</button><button class="quiet" data-do="more" data-v="${k}">Клип</button></div>`;
    return `<article class="shot ${flaw||old?"flaw":""}" id="shot-${k}"><button class="pic" data-do="view" data-v="${k}" aria-label="Открыть: ${name}">
    ${hasImage(k)?`<img loading="lazy" decoding="async" alt="" src="${previewURL(P.id,k,P.file_v?.["images/"+k+".png"])}">`:icon("clips")}
    <span class="slate">${h.n}.${h.i+1}${clip?icon("play"):""}</span>${old||flaw?'<span class="flag">!</span>':""}</button>
    ${grid?"":`<b>${name}</b><p class="mute">${esc(h.beat||h.text)}</p>
      ${old?'<p class="err">Текст изменился. Проверьте кадр.</p>':""}${flaw?`<p class="err">${esc(problem||"Есть замечания")}</p>`:""}${controls}`}</article>`;
  }).join("")}</div>
  ${bad.length?`<p class="mute">Осталось проверить: ${bad.length}. Откройте фильтр «Проверить».</p>`:approveBox("images","Утвердить кадры")}`;
}
function jumpToFrame(){
  if(!requestedKey||tab!=="frames")return;
  const k=requestedKey;requestedKey="";
  const el=document.getElementById("shot-"+k);
  if(!el)return toast("Этот план пока без кадра");
  el.scrollIntoView({block:"center"});view(k);
}
function stepViewer(n){
  const items=[...document.querySelectorAll(".pic[data-do=view]")];
  const active=items.findIndex(el=>el.dataset.v===$("#viewer").dataset.k);
  if(active>=0 && items[active+n])view(items[active+n].dataset.v);
}
function view(k){
  const v=$("#viewer"), shot=allShots().find(h=>h.key===k);
  if(!shot)return;
  const clip=clipOf(k), isPic=clip&&/\.(png|jpe?g|webp)$/i.test(clip);
  const items=[...document.querySelectorAll(".pic[data-do=view]")],i=items.findIndex(el=>el.dataset.v===k);
  v.dataset.k=k;
  v.innerHTML=`<div class="viewerHead"><b>${shotName(shot)}</b><span>${i+1} / ${items.length}</span>${tool("close","Закрыть")}</div>
   <div class="pan">${clip&&!isPic?`<video controls playsinline src="${file("clips",clip)}${ver("clips/"+clip)}"></video>`:`<img alt="Кадр ${k}" src="${clip?file("clips",clip)+ver("clips/"+clip):file("images",k+".png")+ver("images/"+k+".png")}">`}</div>
   <div class="foot"><p>${esc(shot.beat||shot.text)}</p>
    <div class="viewerTools">${tool("left","Предыдущий кадр","prevFrame","",i<=0?"disabled":"")}
    <button class="quiet" data-do="frameOpen" data-v="${k}">Клип</button>
    <button class="quiet" data-do="frameDetail" data-v="${k}">Детали</button>
    ${tool("right","Следующий кадр","nextFrame","",i+1>=items.length?"disabled":"")}</div></div>`;
  const pan=v.querySelector(".pan");
  if(pan.querySelector("img")){
    let touch;
    pan.onclick=()=>pan.classList.toggle("zoom");
    pan.ontouchstart=e=>{touch=e.touches.length===1?e.touches[0]:null};
    pan.ontouchend=e=>{
      if(!touch||pan.classList.contains("zoom")||!e.changedTouches[0])return;
      const dx=e.changedTouches[0].clientX-touch.clientX,dy=e.changedTouches[0].clientY-touch.clientY;
      if(Math.abs(dx)>55 && Math.abs(dx)>2*Math.abs(dy))stepViewer(dx<0?1:-1);
    };
  }
  if(!v.open)v.showModal();
}


const cap = s => { s = String(s || ""); return s.charAt(0).toUpperCase() + s.slice(1); };

/* ---------- ход работы ---------- */
function vNow() {
  const a = P.autopilot || {}, S = P.status, run = STAGES.find(([k]) => S[k].state == "running");
  let cls = "", title, note = "", buttons;
  const start = t => `<button data-do="launch">${t}</button>`;
  if (busy()) {
    title = P.stopping ? "Останавливаю…" : "Команда работает";
    note = a.state == "running" ? cap(a.msg) : run ? `${run[1]}: ${S[run[0]].msg || "идёт работа"}` : "";
    buttons = pushOn || pushHint() ? "" : `<button class="quiet" data-do="pushOn">Сообщить, когда понадоблюсь</button>`;
    if (P.stopping) note = "Дождусь конца текущего шага. Готовое сохранится.";
    else if (a.state == "running") buttons += `<button class="quiet" data-do="stop">Остановить</button>`;
  } else if (a.state == "waiting") {
    cls = "you"; title = "Нужно ваше решение"; note = cap(String(a.msg||"").replace(/^ждёт вас: /, ""));
    const go = (t, s) => `<button data-do="tab" data-v="${t}">${s}</button>`;
    buttons = {script: go("script", "Читать сценарий"), facts: go("script", "Открыть факты"), images: go("frames", "Смотреть кадры"), frames: go("frames", "Смотреть кадры")}[a.need] || start(a.need == "money" ? "Разрешить траты" : "Продолжить работу");
    if (["facts", "frames"].includes(a.need)) buttons += `<button class="quiet" data-do="resume">Продолжить работу</button>`;
  } else if (a.retry_at) {
    title = "Сбой, продолжу сам"; note = cap(a.msg); buttons = start("Продолжить сейчас") + `<button class="quiet" data-do="stop">Остановить</button>`;
  } else if (a.state == "error" || STAGES.some(([k]) => S[k].state == "error")) {
    const bad = STAGES.find(([k]) => S[k].state == "error");
    cls = "bad"; title = "Работа остановилась"; note = bad ? `${bad[1]}: ${S[bad[0]].msg}` : cap(a.msg); buttons = start("Запустить снова");
  } else if (a.state == "stopped") {
    title = "Остановлено вами"; note = "Всё готовое сохранилось. Команда продолжит с того же места."; buttons = start("Продолжить работу");
  } else if (P.outputs.length) { title = P.youtube && P.youtube.id ? "Ролик на YouTube" : "Ролик готов"; buttons = `<button data-do="tab" data-v="video">Смотреть видео</button><button class="quiet" data-do="launch">Доделать недостающее</button>`; }
  else if(P.script){
    title="Сценарий в проекте";note="Можно загрузить свои материалы или продолжить с автопилотом.";
    buttons=`<button data-do="materials">Кадры и голос</button><button class="quiet" data-do="launch">Автопилот</button>`;
  }
  else { title = "Команда готова начать"; note = P.video ? "Образец: " + (P.video.title || P.video.url) : "Образец команда найдёт на YouTube сама."; buttons = start("Запустить команду")+`<button class="quiet" data-do="importText">Свой сценарий</button>`; }
  return `<section class="now ${cls}"><strong>${title}</strong>${note ? `<p>${esc(note)}</p>` : ""}<div class="mute">По журналу ≈ ${usd(P.spent_usd)}</div>${buttons ? `<div class="row">${buttons}</div>` : ""}</section>
  ${projectTools()}${production()}<h2 class="stageTitle">Этапы</h2><ul class="steps">${STAGES.map(([k, t]) => `<li class="${S[k].state}"><span>${t}</span>${["script","images","scenes","montage"].includes(k)?tool("right","Открыть раздел «"+t+"»","tab",({script:"script",images:"frames",scenes:"frames",montage:"video"})[k]):""}<span class="mute">${esc(S[k].msg || ({todo: "ещё не начат", done: "готово", running: "идёт работа", error: "ошибка", waiting: "ждёт"})[S[k].state])}</span></li>`).join("")}</ul>
  <details id="log" ${logOpen ? "open" : ""}><summary>Журнал</summary><pre>${esc((P.log || []).slice().reverse().join("\n")) || "Пока пусто"}</pre></details>
  <button class="text danger" data-do="remove">Удалить ролик</button>`;
}

/* ---------- сценарий ---------- */
const VERDICT = {imprecise: "Неточно", wrong: "Ошибка", not_found: "Нет в источниках"};
function approveBox(what, text) {
  if (busy()) return `<p class="mute">Команда работает, изменить пока нельзя.</p>`;
  if (P.approval[what]) return `<p class="ok">${what == "script" ? "Сценарий утверждён" : "Кадры утверждены"}</p>`;
  return `<button class="wide" data-do="approve" data-v="${what}">${text}</button>`;
}
// scriptEn: показать английский текст диктора вместо русского
function vScript() {
  const s = P.script, ru = P.ru || {lines: {}, chapters: {}, edited: []}, has = Object.keys(ru.lines).length > 0, inRu = has && !scriptEn;
  if (!s) return empty("Сценария ещё нет","Запустите автопилот из обзора или добавьте свои реплики.",`<button data-do="importText" ${busy()?"disabled":""}>${scriptNotes.has(P.id)?"Продолжить черновик":"Вставить текст"}</button>`);
  const rv = P.review, bad = P.fact_problems || [], ids = new Set(bad.map(b => b.id).filter(Boolean)), claims = ((P.facts || {}).claims || []).filter(c => ids.has(c.id));
  const unseen = [...new Set(bad.filter(b => b.why == "не проверена").map(b => b.n))], cites = [...new Set(bad.filter(b => b.cite).map(b => b.n))], fixes = Object.keys((P.facts || {}).fixes || {}).filter(n => claims.some(c => c.n == n));
  const dis = busy() ? "disabled" : "";
  let ch = "";
  return `<h2>${esc(s.title_ru || s.title)}</h2>${s.title_ru ? `<p class="mute">${esc(s.title)}</p>` : ""}
  <p class="mute">${plural(s.scenes.length, "сцена", "сцены", "сцен")}, ≈ ${Math.floor((s.est_seconds||0)/60)}:${lz(Math.round(s.est_seconds||0)%60)}${rv ? `. Оценка редактора ${esc(rv.score)} из 10` : ""}</p>
  ${rv && rv.verdict ? `<p>${esc(rv.verdict)}</p>` : ""}
  ${bad.length && P.fact_gate ? `<h2>Факты требуют внимания</h2>
    ${unseen.length ? `<p>Не проверены сцены: ${unseen.join(", ")}.</p><button class="quiet" data-do="facts" ${dis}>Проверить историю</button>` : ""}
    ${cites.length ? `<p>Цитаты в сценах ${cites.join(", ")} сверяются на компьютере.</p>` : ""}
    ${fixes.length ? `<button class="wide" data-do="fix" ${dis}>Исправить по источникам</button>` : ""}
    ${claims.map(c => `<div class="fact"><p><span class="err">${VERDICT[c.verdict] || esc(c.verdict)}</span>, сцена ${c.n}: ${esc(c.claim)}</p><div class="mute">${esc(c.note)}</div><button class="text" data-do="source" data-v="${esc(c.id)}" ${dis}>У меня есть источник</button></div>`).join("")}` : ""}
  ${has ? `<div class="seg"><button data-do="scriptLang" data-v="" aria-pressed="${inRu}">По-русски</button><button data-do="scriptLang" data-v="1" aria-pressed="${!inRu}">English</button></div>
    <p class="mute">${inRu ? "Читайте и правьте на русском. После утверждения студия перенесёт ваши правки в английский текст." : "Этот текст прочитает диктор."}</p>` : `<p class="mute">Русского текста пока нет, он появится, когда сценарий будет ждать утверждения.</p>`}
  <div class="searchBox">${icon("search")}<input id="sceneSearch" type="search" value="${esc(sceneQuery)}" aria-label="Поиск по сценарию" placeholder="Текст или номер сцены"></div><small id="sceneCount" class="mute" role="status"></small>
  ${s.scenes.map(c => `${c.chapter && c.chapter != ch ? `<p class="chapter">${esc((ch = c.chapter, inRu && ru.chapters[ch] || ch))}</p>` : ""}<div class="scene" data-n="${c.n}"><b>${c.n}</b><p>${esc(inRu && ruText(c) || c.narration)}${ru.edited.includes(c.n) ? `<span class="mute"><br>${inRu ? "Ваша правка" : "Здесь есть ваша русская правка, перевод будет после утверждения"}</span>` : ""}</p>${c.cite ? "<span></span>" : `<button class="icon" data-do="edit" data-v="${c.n}" aria-label="Изменить сцену ${c.n}" ${dis}>${svg("M4 20l1-5L16 4l4 4L9 19z")}</button>`}<div class="sceneMeta"><span>≈ ${narrationTime(c.narration)} сек.</span>${shotsOf(c).some(h=>hasImage(h.key)||clipOf(h.key))?`<button class="text" data-do="sceneFrame" data-v="${c.n}">${icon("image")}К кадру</button>`:""}</div></div>`).join("")}
  <div class="row">${approveBox("script", "Утвердить сценарий")}</div>`;
}

/* ---------- кадры ---------- */
const shotName = h => `Сцена ${h.n}${h.i ? `, план ${h.i + 1}` : ""}`;

/* ---------- видео ---------- */
function vVideo() {
  const lang = f => f.replace(/^video_|\.mp4$/g, ""), sh = P.shorts || [];
  if (!P.outputs.length && !sh.length && !P.excerpts?.length) return empty("Видео ещё не собрано","Настройте оформление и звук перед монтажом.",`<button data-do="look" ${busy()?"disabled":""}>${icon("tune")} Стиль монтажа</button>`);
  return P.outputs.map(o => { const l = lang(o), u = file("output", o) + ver("output/" + o);
    return `<h2>${esc(CFG.voices[l] || l)}</h2><video data-lang="${esc(l)}" controls playsinline preload="metadata" src="${u}"></video>${timeline(l)}<div class="row"><a class="btn quiet" href="${u}" download="${esc(P.name)} ${esc(l)}.mp4">Скачать видео</a>${P.seo_files.includes(`seo_${l}.txt`) ? `<button class="quiet" data-do="seo" data-v="${esc(l)}">Название и описание</button>` : ""}</div>${Excerpts.launchButton(l)}`; }).join("")
  + Excerpts.shelf()
  + (sh.length ? `<h2>Shorts</h2><div class="shorts">${sh.map(s => `<video controls playsinline preload="metadata" src="${file("output", s.file)}${ver("output/" + s.file)}"></video>`).join("")}</div>` : "");
}

/* ---------- публикация ---------- */
const PRIVACY = {private: ["Только я", "Ролик увидите только вы. Открыть его всем можно потом в YouTube Studio."], unlisted: ["По ссылке", "Ролик увидят те, кому вы дадите ссылку."],
  schedule: ["Все, в назначенное время", "До этого времени ролик видите только вы."], public: ["Все, сразу", "Ролик сразу увидят все, подписчикам может прийти уведомление."]};
const outLangs = () => P.outputs.map(o => o.replace(/^video_|\.mp4$/g, ""));
const tubeLang = () => { const ls = outLangs(), y = P.youtube || {}; return y.id ? y.lang : ls.includes(pubLang) ? pubLang : ls.includes("en") ? "en" : ls[0]; };
function pubBlock(l) {      // что мешает отправить; пусто — можно
  if (P.fact_gate && (P.fact_problems || []).length) return "Сначала разберитесь с фактами на вкладке «Сценарий».";
  if (!(P.cues || {})[l]) return "Видео собрано старой версией студии. Соберите его заново, чтобы субтитры совпали.";
  if (!TUBE) return "Проверяю подключение канала…";
  if(TUBE.unavailable)return "Связь с YouTube прервалась. Проверю ещё раз автоматически.";
  if (!TUBE.channel) return "Канал ещё не подключён. Это делается один раз в полной версии, лучше на компьютере: ролик → «Публикатор».";
  return "";
}
function vPub() {
  if (!P.outputs.length) return "";
  const y = P.youtube || {}, l = tubeLang(), ls = outLangs(), cv = (P.covers || {})[l], ts = (((P.pack || {})[l] || {}).titles || []), m = P.status.montage, dis = busy() ? "disabled" : "", why = pubBlock(l), n = m.msg || "";
  return `<div class="toolPair"><button class="quiet" data-do="check">${icon("tasks")}Проверка</button><button class="quiet" data-do="makeShort" ${P.script?dis:"disabled"}>${icon("clips")}Собрать Short</button></div>
  <h2>Публикация на YouTube</h2>
  ${m.state == "running" ? `<p class="run" role="status">${esc(cap(n))}</p>` : m.state == "error" ? `<p class="err">${esc(n)}</p>` : ""}
  ${y.id ? `<p>Ролик загружен: <a href="https://youtu.be/${esc(y.id)}" target="_blank" rel="noopener">youtu.be/${esc(y.id)}</a></p>${(y.warn || []).map(w => `<p class="err">${esc(cap(w))}</p>`).join("")}`
    : ls.length > 1 ? `<label>Какое видео<select id="pubLang">${ls.map(k => `<option value="${esc(k)}" ${k == l ? "selected" : ""}>${esc(CFG.voices[k] || k)}</option>`).join("")}</select></label>` : ""}
  ${cv?.items?.length&&ts.length?`<button class="quiet wide" data-do="mockFeed">${icon("image")}Сравнить обложки в ленте</button>`:""}
  <h3>Обложка</h3>
  ${cv ? `<div class="covers">${cv.items.map((h, i) => `<button data-do="cover" data-v="${i}" aria-pressed="${i == cv.pick}" ${dis}><img alt="Обложка: ${esc(h.text)}" src="${file("output", h.file)}${ver("output/" + h.file)}"><span>${i == cv.pick ? "Выбрана" : "Выбрать"}</span></button>`).join("")}</div><button class="text" data-do="coverText" ${dis}>Изменить надпись на выбранной</button>`
    : P.has_thumb ? `<p class="mute">Фон готов, осталось добавить надпись.</p><button class="quiet" data-do="covers" ${dis}>Сделать обложки</button>`
    : `<p class="mute">Без обложки YouTube поставит случайный кадр.</p><button class="quiet" data-do="thumb" ${dis}>Нарисовать фон обложки</button>`}
  <h3>Название</h3>
  ${ts.length ? `<p>${esc(ts[0].title)}</p>${ts[0].notes.map(x => `<p class="mute">${esc(x)}</p>`).join("")}<button class="text" data-do="titles" ${dis}>Выбрать другое</button>` : `<p class="mute">Команда предложит варианты названия, описание и теги.</p><button class="quiet" data-do="makeSeo" ${dis}>Подготовить тексты</button>`}
  ${why ? `<p class="mute">${why}</p>` : ""}
  <div class="row"><button data-do="publish" ${dis || (why ? "disabled" : "")}>${y.id ? "Обновить на YouTube" : "Загрузить на YouTube"}</button>${y.id ? `<a class="btn quiet" href="https://studio.youtube.com/video/${esc(y.id)}/edit" target="_blank" rel="noopener">YouTube Studio</a>` : ""}</div>`;
}
const lz = n => String(n).padStart(2, "0"), localTime = d => `${d.getFullYear()}-${lz(d.getMonth() + 1)}-${lz(d.getDate())}T${lz(d.getHours())}:${lz(d.getMinutes())}`;
function soon() { const d = new Date(); d.setUTCHours(17, 0, 0, 0); if (d - Date.now() < 3 * 36e5) d.setUTCDate(d.getUTCDate() + 1); return d; }   // вечер в Европе, день в США — как в полной версии
function publish() {
  const l = tubeLang(), y = P.youtube || {}, others = Object.keys(CFG.tube_langs).filter(k => k != l);
  const send = body => post("publish", {lang: l, ...body}).then(() => toast("Отправка началась. Телефон можно закрыть."));
  const more = `<label class="check"><input type="checkbox" name="tr" checked>Перевести название, описание и субтитры: ${plural(others.length, "язык", "языка", "языков")}</label>
  <label class="check"><input type="checkbox" name="ai" checked>Пометить кадры как созданные ИИ</label><p class="mute">YouTube требует эту пометку для реалистичных кадров, созданных ИИ.</p>`;
  if (y.id) return sheet(`<h2>Обновить на YouTube?</h2><p>Название, описание, обложка и недостающие субтитры обновятся. Само видео и то, кто его видит, не изменятся.</p>${more}${foot("Обновить")}`, f => send({langs: f.get("tr") ? others : [], ai: !!f.get("ai")}));
  sheet(`<h2>Загрузить на YouTube</h2><p>Канал «${esc(TUBE.channel.title)}»</p>
  <label>Кто увидит<select name="privacy">${Object.entries(PRIVACY).map(([k, [t]]) => `<option value="${k}">${t}</option>`).join("")}</select></label><p class="mute" id="pvHint">${PRIVACY.private[1]}</p>
  <label id="pvTime" hidden>Когда открыть, по времени телефона<input type="datetime-local" name="at" value="${localTime(soon())}"></label>
  ${more}${foot("Загрузить")}`, f => {
    const privacy = f.get("privacy"), at = new Date(f.get("at"));
    if (privacy == "schedule" && !(at - Date.now() > 20 * 6e4)) { toast("Выберите время хотя бы на 20 минут позже текущего"); return false; }
    return send({privacy, at: privacy == "schedule" ? at.toISOString().slice(0, 19) + "Z" : "", langs: f.get("tr") ? others : [], ai: !!f.get("ai")});
  });
}
function titles() {
  const l = tubeLang(), ts = P.pack[l].titles;
  sheet(`<h2>Название</h2>${ts.map((t, i) => `<label class="check top"><input type="radio" name="t" value="${i}" ${i ? "" : "checked"}><span>${esc(t.title)}${t.notes.map(n => `<small>${esc(n)}</small>`).join("")}</span></label>`).join("")}
  <label>Своё название · <output id="titleCount">0 / 100</output><input name="own" maxlength="100"></label>${foot("Сохранить")}`, async f => {
    await api(`projects/${P.id}/title/${l}`, "PUT", {title: f.get("own").trim() || ts[+f.get("t")].title}); await load();
  });
}
function coverText() {
  const l = tubeLang(), c = P.covers[l], h = c.items[c.pick];
  sheet(`<h2>Надпись на обложке</h2><label>Текст, 2–4 слова<input name="text" maxlength="60" required value="${esc(h.text)}"></label><label>Какое слово выделить жёлтым<input name="accent" maxlength="60" value="${esc(h.accent || "")}"></label>${foot("Перерисовать")}`, async f => {
    await api(`projects/${P.id}/covers/${l}/${c.pick}`, "PUT", {text: f.get("text").trim(), accent: f.get("accent").trim()}); await load();
  });
}

/* ---------- свой клип или кадр ---------- */
async function more(k) {
  const h = allShots().find(x => x.key == k), id = P.id, mine=seq;
  const {prompt} = await api(`projects/${id}/shots/${k}/prompt`);
  if(mine!==seq||!h)return;
  const off=busy();
  sheet(`<h2>${shotName(h)}</h2><p class="mute">Кадр можно оживить во Flow и загрузить клип сюда. Без клипа студия оживит кадр движением камеры.</p>
  ${hasImage(k) ? `<a class="btn quiet wide" href="${file("images", k + ".png")}" download="scene-${k.replace("_", "-")}.png">1. Скачать кадр</a>` : ""}
  <label>2. Промпт для Flow<textarea id="flow" readonly rows="4">${esc(prompt)}</textarea></label><button type="button" class="quiet wide" data-do="copyFlow">Скопировать промпт</button>
  <label class="btn wide pick ${off ? "off" : ""}"><span id="up">${off ? "Команда работает, загрузить пока нельзя" : clipOf(k) ? "3. Заменить клип или кадр" : "3. Загрузить клип или кадр"}</span><input type="file" id="own" data-key="${k}" data-pid="${id}" accept="video/mp4,video/quicktime,video/webm,image/png,image/jpeg,image/webp" ${off ? "disabled" : ""}></label>
  <div class="row"><button type="submit" class="quiet">Закрыть</button></div>`, () => {});
}
const EXT = {"video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm", "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"};
function upload(pid, key, f, progress) {
  return new Promise((yes, no) => {
    const ext = EXT[f.type] || (f.name.match(/\.(mp4|mov|webm|png|jpe?g|webp)$/i) || [""])[0].toLowerCase();
    if (!ext) return no(new Error("Нужно видео mp4, mov, webm или картинка png, jpg, webp"));
    const x = new XMLHttpRequest(), fd = new FormData();
    fd.append("files", f, `scene-${key.replace("_", "-")}${ext}`);
    x.open("POST", `/api/projects/${pid}/media`); x.setRequestHeader("X-Studio-App", "1");
    x.upload.onprogress = e => e.lengthComputable && progress(Math.round(e.loaded / e.total * 100));
    x.onerror = () => no(new Error("Связь прервалась, файл не загружен"));
    x.onload = () => {
      let j = {}; try { j = JSON.parse(x.responseText); } catch {}
      if (x.status == 401) no(new Locked("Нужно войти"));
      else if (x.status != 200) no(new Error(typeof j.detail == "string" ? j.detail : "Файл не загружен, попробуйте ещё раз"));
      else if (!j.placed.length) no(new Error("Студия не смогла прочитать этот файл"));
      else yes();
    };
    x.send(fd);
  });
}
document.addEventListener("change", async e => {
  const t = e.target;
  if (t.id == "pubLang") { pubLang = t.value; draw(); }
  if (t.name == "privacy") { $("#pvHint").textContent = PRIVACY[t.value][1]; $("#pvTime").hidden = t.value != "schedule"; }
  if (t.id == "own" && t.files[0]) {
    const label = $("#up"), was = label.textContent; t.disabled = true;
    try {
      await upload(t.dataset.pid, t.dataset.key, t.files[0], n => { label.textContent = n < 100 ? `Загружаю, ${n}%` : "Студия проверяет файл…"; });
      if (t.isConnected && $("#sheet").open) $("#sheet").close();
      toast("Файл загружен"); await load();
    } catch (x) { label.textContent = was; t.disabled = false; t.value = ""; fail(x); }
  }
});

/* ---------- окна ---------- */
function sheet(html, submit) {
  const d = $("#sheet");
  d.scrollTop=0;
  d.innerHTML = `<form method="dialog">${html}</form>`;
  const form = d.querySelector("form");
  const heading=form.querySelector("h2");
  d.setAttribute("aria-label",heading?.textContent||"Студия");
  if(heading){heading.tabIndex=-1;heading.setAttribute("autofocus","")}
  form.onsubmit = async e => {
    e.preventDefault();
    const b = form.querySelector("[type=submit]");
    if(b.disabled)return;
    b.disabled=true; form.setAttribute("aria-busy","true");
    try { if (await submit(new FormData(form)) !== false && form.isConnected) d.close(); } catch (x) { if (x instanceof Locked) d.close(); fail(x); }
    b.disabled = false; form.removeAttribute("aria-busy");
  };
  if (!d.open) d.showModal();
  if(heading)heading.focus({preventScroll:true});
  d.scrollTop=0;
}
const foot = (t, cls = "") => `<div class="row"><button type="button" class="quiet" data-do="close">Отмена</button><button type="submit" class="${cls}">${t}</button></div>`;
const ask = (title, text, yes, fn) => sheet(`<h2>${title}</h2><p>${text}</p>${foot(yes)}`, fn);

function login() {
  editDraft=draft=freshDraft();scriptNotes.clear();sourceFeed=null;
  listQuery="";listFilter="all";searchOpen=false;filterOffset=0;returnCard=null;
  parentPage="";pageScroll=0;returnTop=false;requestedKey="";
  clearTimeout(timer); seq++; P = null; drawn = "";
  for (const d of ["#sheet", "#viewer"]) if ($(d).open) $(d).close();
  LIST=null;TUBE=null;queueData=null;CFG=null;
  $("#tabs").hidden = true; $("#head").innerHTML = "<h1>Steppe Studio</h1>";
  $("#main").innerHTML = `<h2>Вход</h2><p class="mute">Имя и пароль те же, что у студии на компьютере.</p><form id="login"><label>Имя<input name="user" autocomplete="username" autocapitalize="none" autocorrect="off" required></label><label>Пароль<input name="password" type="password" autocomplete="current-password" required></label><div class="row"><button type="submit">Войти</button></div></form>`;
  $("#login").onsubmit = async e => {
    e.preventDefault(); const f = new FormData(e.target), b = e.target.querySelector("button"); b.disabled = true;
    try { await api("mobile/login", "POST", {user: f.get("user"), password: f.get("password")}); hush(); await show(); shared(); syncPush(); } catch (x) { toast(x.message); b.disabled = false; }
  };
}

function launch() {
  const o = P.auto || {}, langs = o.langs || ["en"], paid = CFG.image_usd > 0;
  sheet(`<h2>Запуск команды</h2><p class="mute">Готовые этапы команда пропустит.</p>
  ${P.script ? "" : `<label>Длина, минут<input name="minutes" type="number" inputmode="numeric" min="2" max="30" value="${o.minutes || 8}" required></label>`}
  <label>Планов на сцену<input name="shots" type="number" inputmode="numeric" min="1" max="5" value="${o.shots || 3}" required></label>
  <p class="mute" id="launchHint"></p>
  <h3>Дополнительно</h3>
  ${[["maps","Карты и схемы"],["thumbnail","Обложка"],["seo","Название и описание"]].map(([k,t])=>`<label class="check switch">${t}<input type="checkbox" name="${k}" ${o[k]===false?"":"checked"}></label>`).join("")}
  <p class="mute">Языки озвучки. Для автодубляжа YouTube оставьте один английский</p>${Object.entries(CFG.voices).map(([k, v]) => `<label class="check"><input type="checkbox" name="langs" value="${k}" ${langs.includes(k) ? "checked" : ""}>${esc(v)}</label>`).join("")}
  <p class="mute">Решения</p><label class="check"><input type="checkbox" name="approve" ${o.approve === false ? "" : "checked"}>Ждать, пока я утвержу сценарий и кадры</label>
  ${paid ? `<label class="check"><input type="checkbox" name="paid" ${o.paid ? "checked" : ""}>Разрешить платные кадры, около ${usd(CFG.image_usd)} за кадр</label>
  <label>Порог автопилота для кадров, $<input name="max" type="number" inputmode="decimal" min="0" max="200" step="0.01" value="${o.max_usd ?? 5}" required></label><p class="mute" id="limitHint"></p>` : ""}${foot("Запустить")}`, async f => {
    const l = f.getAll("langs");
    if (!l.length) { toast("Выберите хотя бы один язык"); return false; }
    await start({maps:f.has("maps"),thumbnail:f.has("thumbnail"),seo:f.has("seo"),minutes: +(f.get("minutes") || o.minutes || 8), shots: +f.get("shots"), langs: l, approve: !!f.get("approve"), paid: paid ? !!f.get("paid") : true, max_usd: +(f.get("max") || 0)});
    if(P && tab!=="now")go("now");
  });
  launchHint();
}
async function start(body) { await api(`projects/${P.id}/autopilot`, "POST", body); await load(); }
const go = t => { location.hash = `${P.id}/${t}`; };
const post = async (path, body) => { await api(`projects/${P.id}/${path}`, "POST", body || {}); await load(); };

function editScene(n) {
  const sc = P.script.scenes.find(c => c.n == n), was = sc.narration, id = P.id, ru = scriptEn ? "" : ruText(sc);
  if (ru) return sheet(`<h2>Сцена ${n}</h2><label>Текст на русском<textarea name="t" maxlength="1000" required>${esc(ru)}</textarea></label><p class="mute">На английский студия переведёт это после утверждения сценария.</p>${foot("Сохранить")}`, async f => {
    const t = f.get("t").trim();
    if (!t) { toast("Текст сцены не может быть пустым"); return false; }
    if (t == ru) return;
    await api(`projects/${id}/ru/${n}`, "PUT", {text: t, was});
    await load();
  });
  sheet(`<h2>Сцена ${n}</h2><label>Что читает диктор<textarea name="t" required>${esc(was)}</textarea></label><p class="mute">Кадр и озвучка этой сцены при необходимости обновятся при следующем запуске.</p>${foot("Сохранить")}`, async f => {
    const t = f.get("t").trim();
    if (!t) { toast("Текст сцены не может быть пустым"); return false; }
    if (t == was) return;
    const fresh = await api("projects/" + id);      // сценарий мог измениться на компьютере
    if ((fresh.running || []).length) throw new Error("Команда уже работает, дождитесь окончания");
    const c = ((fresh.script || {}).scenes || []).find(x => x.n == n);
    if (!c || c.narration != was) throw new Error("Сцену уже изменили на другом устройстве. Скопируйте свой текст, закройте окно и откройте сцену снова.");
    c.narration = t; delete fresh.script.warnings; delete fresh.script.est_seconds;
    await api(`projects/${id}/script`, "PUT", {script: fresh.script});
    await load();
  });
}

/* ---------- уведомления ---------- */
let pushOn = false;
const canPush = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const iPhone = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform == "MacIntel" && navigator.maxTouchPoints > 1);
function pushHint() {       // почему включить нельзя; пусто — можно
  if (!isSecureContext) return "Уведомления работают только по адресу с HTTPS. Как его получить, написано в README студии.";
  if (!canPush()) return iPhone && !navigator.standalone ? "Сначала добавьте студию на экран «Домой» и откройте её оттуда. Нужна iOS 16.4 или новее." : "Этот браузер не поддерживает уведомления.";
  if (Notification.permission == "denied") return "Уведомления запрещены. Разрешите их для студии в настройках телефона или браузера.";
  return "";
}
const keyBytes = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - s.length % 4) % 4)), c => c.charCodeAt(0));
async function subscribe(test) {
  const reg = await Promise.race([navigator.serviceWorker.ready, new Promise((_, no) => setTimeout(() => no(new Error("Программа ещё не готова. Закройте её, откройте снова и повторите.")), 10000))]);
  const key = keyBytes((await api("mobile/push")).key);
  let sub = await reg.pushManager.getSubscription();
  const old = sub && sub.options.applicationServerKey && new Uint8Array(sub.options.applicationServerKey);
  if (old && (old.length != key.length || old.some((b, i) => b != key[i]))) { await sub.unsubscribe(); sub = null; }   // студию переустановили
  if (!sub && !test) return;
  if (!sub) try { sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: key}); }
    catch { throw new Error("Телефон не смог подключиться к службе уведомлений. Проверьте интернет и попробуйте снова."); }
  const {endpoint, keys} = sub.toJSON();
  try { await api("mobile/push", "POST", {endpoint, keys, test}); } catch (e) { if (test) await sub.unsubscribe(); throw e; }
  pushOn = true;
}
async function enablePush() {
  const why = pushHint();
  if (why) throw new Error(why);
  if (await Notification.requestPermission() != "granted") throw new Error("Без разрешения телефона уведомления не придут");
  await subscribe(true);
  toast("Уведомления включены, пробное уже отправлено");
}
async function disablePush() {
  pushOn = false;
  if (!canPush()) return;
  const reg = await navigator.serviceWorker.getRegistration("/m/"), sub = reg && await reg.pushManager.getSubscription();
  if (!sub) return;
  await api("mobile/push", "DELETE", {endpoint: sub.endpoint});
  await sub.unsubscribe();
}
async function syncPush() {     // при каждом открытии: студия могла забыть телефон, а телефон — сменить адрес
  if (!isSecureContext || !canPush() || Notification.permission != "granted") return;
  try { await subscribe(false); drawn = ""; if (P||(!route().id&&(route().page==="clips"?queueData:LIST)))draw(); } catch {}
}
function menu() {
  const why = pushHint();
  sheet(`<h2>Оформление</h2>
  <div class="seg">${[["dark","Тёмное"],["light","Светлое"],["auto","Авто"]].map(([k,v])=>`<button type="button" data-do="theme" data-v="${k}" aria-pressed="${getPref("theme","dark")===k}">${v}</button>`).join("")}</div>
  <h2>Уведомления</h2><p class="mute">${why || (pushOn ? "Включены. Студия сообщит, когда нужно ваше решение, ролик готов или работа остановилась." : "Студия сообщит, когда нужно ваше решение, ролик готов или работа остановилась.")}</p>
  ${why ? "" : `<button type="button" class="wide ${pushOn ? "quiet" : ""}" data-do="${pushOn ? "pushOff" : "pushOn"}">${pushOn ? "Выключить уведомления" : "Включить уведомления"}</button>`}
  <h2>Студия</h2><p class="mute">Мобильная версия 5.23 · Сервер ${esc(CFG.version)}</p>
  <button type="button" class="quiet wide" data-do="studioHealth">${icon("refresh")}Состояние студии</button><div class="row"><a class="btn quiet" href="/">Полная версия</a><button type="button" class="quiet" data-do="logout">Выйти</button></div><div class="row"><button type="submit" class="quiet">Закрыть</button></div>`, () => {});
}

async function copy(t) {
  try {await navigator.clipboard.writeText(t.value)}
  catch{t.select();if(!document.execCommand("copy"))throw Error("Текст выделен. Выберите «Копировать» вручную.")}
  toast("Скопировано");
}

/* ---------- нажатия ---------- */

function openProject(v){
  parentPage=route().page||"";pageScroll=scrollY;
  if(!parentPage){
    filterOffset=$(".filters")?.scrollLeft||0;
    const id=v.split("/")[0],card=$('.film[data-id="'+id+'"] .cardOpen');
    returnCard=card&&card.getBoundingClientRect().top>0&&card.getBoundingClientRect().top<innerHeight?{id,top:card.getBoundingClientRect().top}:null;
  }
  pref("last",v.split("/")[0]);location.hash=v;
}
function home(){
  if(!route().id && !location.hash)return show();
  returnTop=true;location.hash=route().id?parentPage:"";
}
function clearSearch(){
  listQuery=""; listFilter="all"; if($("#filmSearch"))$("#filmSearch").value=""; filterFilms();
}
function mockFeed(){
  const l=tubeLang(), cv=P.covers[l], titles=P.pack[l].titles;
  sheet(`<h2>Как в ленте</h2><p class="mute">Сравните обложки с разными названиями. Этот просмотр не меняет проект.</p>
    <label>Название<select id="compareTitle">${titles.map(t=>`<option>${esc(t.title)}</option>`).join("")}</select></label>
    <div class="mockFeed">${cv.items.map((item,i)=>`<article><img alt="${esc(item.text)}" src="${file("output",item.file)}${ver("output/"+item.file)}">
      <div><b>${esc(titles[0].title)}</b><span class="mute">${esc(TUBE?.channel?.title||P.name)} · ${i===cv.pick?"Выбрана":"Вариант "+(i+1)}</span></div></article>`).join("")}</div>
    <button class="wide quiet" type="submit">Закрыть</button>`,()=>{});
}

/* Точки перехода из последнего монтажа. Не озвучиваем текст и не запускаем рендер без подтверждения. */
function timeline(l){
  const durations=P.timings?.[l], scenes=P.script?.scenes;
  if(!durations?.length || scenes?.length!==durations.length)return "";
  let t=0;
  const rows=scenes.map((scene,i)=>{
    const start=t; t+=Number(durations[i]);
    return `<button type="button" data-do="seek" data-v="${esc(l)}/${start}"><span>${Math.floor(start/60)}:${lz(Math.floor(start%60))}</span><b>${esc(ruText(scene)||scene.narration)}</b></button>`;
  }).join("");
  return `<details class="timeline"><summary>${icon("clock")}Перейти к сцене · ${scenes.length}</summary><div>${rows}</div></details>`;
}
function seek(v){
  const [lang,time]=v.split("/");
  const target=[...document.querySelectorAll("video[data-lang]")].find(el=>el.dataset.lang===lang);
  if(!target)return;
  target.scrollIntoView({block:"center"});
  if(target.error)return toast("Не удалось открыть файл монтажа");
  target.currentTime=Number(time);
  target.play().catch(()=>toast("Нажмите воспроизведение на видео"));
}
function singleStage(stage){
  if(busy()||!P.script)return;
  const voice=stage==="voice", pid=P.id;
  const langs=Object.entries(CFG.voices).filter(([k])=>voice||P.audio_langs?.includes(k));
  if(!langs.length)return toast("Сначала озвучьте сценарий");
  const current=P.auto?.langs?.find(k=>langs.some(([l])=>l===k))||langs[0][0];
  sheet(`<h2>${voice?"Озвучить ролик":"Собрать видео"}</h2>
    <p class="mute">${voice?"Студия озвучит новые и изменённые сцены. Перевод и синтез речи могут быть платными.":"Используются текущие кадры, оформление и звук. Готовый видеофайл выбранного языка будет заменён. Публикация не запустится."}</p>
    <label>Язык<select name="lang">${langs.map(([k,t])=>`<option value="${esc(k)}" ${k===current?"selected":""}>${esc(t)}</option>`).join("")}</select></label>
    ${voice?`<p class="mute">Английский диктор · ${esc(CFG.narrators?.[P.narrator]||P.narrator)}</p>`:""}
    ${voice?"":`<div class="note">${outroSeconds(P.look)?"Финальная заставка добавит "+outroSeconds(P.look)+" сек.":"Без финальной заставки."}
      <button class="text" type="button" data-do="look">Стиль монтажа</button></div>`}
    ${foot(voice?"Озвучить":"Начать монтаж")}`,async f=>{
      if(P?.id!==pid||busy())throw Error("Проект занят. Повторите позже.");
      const lang=f.get("lang");
      if(!voice && P.stale_voice?.[lang]?.length)throw Error("После правок нужна новая озвучка");
      if(!voice && P.fact_gate && P.fact_problems?.length)throw Error("Сначала проверьте факты в сценарии");
      await post(stage,{langs:[lang]});toast(voice?"Озвучка началась":"Монтаж начался");
    });
}
function narratorSheet(){
  const pid=P.id, before=P.narrator;
  sheet(`<h2>Английский диктор</h2>${Object.entries(CFG.narrators||{}).map(([k,t])=>`<label class="check top"><input type="radio" name="narrator" value="${esc(k)}" ${before===k?"checked":""} required>${esc(t)}</label>`).join("")}
    <p class="mute">После смены голоса нужно заново озвучить английские реплики и собрать видео. Сейчас сохранится только выбор диктора.</p>${foot("Сохранить")}`,async f=>{
      const narrator=f.get("narrator");
      if(before===narrator)return;
      if(P?.id!==pid||P.narrator!==before)throw Error("Настройки изменились. Откройте выбор диктора заново.");
      await api("projects/"+pid+"/narrator","PUT",{narrator});await load();toast("Диктор выбран");
    });
}
function production(){
  const disabled=busy()?"disabled":"";
  return `<details class="production" id="production" ${productionOpen?"open":""}><summary>${icon("settings")}Управление этапами</summary>
    ${Object.keys(CFG.narrators||{}).length?`<button class="narrator" data-do="narrator" ${disabled}><span>Диктор EN<small>${esc(CFG.narrators[P.narrator]||"Выбрать")}</small></span>${icon("right")}</button>`:""}
    ${P.script?`<div class="toolPair"><button class="quiet" data-do="single" data-v="voice" ${disabled}>Озвучить</button><button class="quiet" data-do="single" data-v="montage" ${disabled}>Собрать видео</button></div>`:""}
    <button class="text" data-do="launch" ${disabled}>Настроить автопилот</button>
    </details>`;
}
let productionOpen=false;
document.addEventListener("toggle",e=>{if(e.target.id==="production"&&e.target.isConnected)productionOpen=e.target.open},true);


const workspaceOps={
  seek, narrator:narratorSheet,single:singleStage,
  mockFeed,
  noOutro:()=>{
    const toggle=$("#sheet form").elements.titles;
    toggle.checked=false; toggle.dispatchEvent(new Event("input",{bubbles:true}));
  },
  ...queueOps, discardFilm, importText, materials, studioHealth,
  actions, sort:sortSheet, ledger, ideas, moreIdeas, creation, preset, look:lookSheet,check:readyCheck,
  inspire:i=>{const ref=sourceFeed.items[i];newFilm(ref.url,ref.title,"",sourceFeed.genre)},
  layout:()=>{layout=layout==="list"?"grid":"list";pref("layout",layout);drawList()},
  search:()=>{searchOpen=!searchOpen;listQuery="";drawList();scrollTo(0,0);if(searchOpen)$("#filmSearch").focus()},
  listFilter:(v,b)=>{listFilter=v;filterFilms();b.scrollIntoView({inline:"nearest",block:"nearest"})},
  resetList:clearSearch,
  section:v=>{const hash=v==="projects"?"":"#"+v;if(hash===location.hash)scrollTo(0,0);else location.hash=hash},
  home,retry:show,open:openProject,tab:go,new:()=>newFilm(),launch,
  similar:id=>{const p=LIST.find(x=>x.id===id);newFilm("",p.name,p.query||p.name)},
  pin:id=>{
    if(pins.has(id))pins.delete(id);
    else {pins.add(id);listOrder="priority";pref("order",listOrder)}
    pref("pins",[...pins].join(","));
    $("#sheet").close();drawList();toast(pins.has(id)?"Закреплено на этом устройстве":"Откреплено");
  },
  theme:k=>{pref("theme",k);applyTheme();for(const b of document.querySelectorAll('[data-do="theme"]'))b.setAttribute("aria-pressed",String(b.dataset.v===k))},
  checkGo:t=>{$("#sheet").close();if(tab===t)scrollTo(0,0);else go(t)},
  edit:n=>{editScene(n);editorHint()},
  scriptLang:v=>{scriptEn=!!v;draw()},
  frameLayout:()=>{pref("frames",getPref("frames","grid")==="grid"?"list":"grid");drawn="";draw()},
  filter:v=>{frameFilter=v;drawn="";draw()},
  sceneFrame:n=>{
    const shot=allShots().find(h=>h.n==n && (hasImage(h.key)||clipOf(h.key)));
    if(!shot)return;
    requestedKey=shot.key;frameFilter="all";go("frames");
  },
  view,prevFrame:()=>stepViewer(-1),nextFrame:()=>stepViewer(1),
  frameOpen:k=>{$("#viewer").close();return more(k)},
  frameDetail:k=>{
    $("#viewer").close();pref("frames","list");drawn="";draw();
    document.getElementById("shot-"+k)?.scrollIntoView({block:"center"});
  },
  makeShort:()=>{
    const l=tubeLang();
    const exclude=new Set(P.fact_gate?(P.fact_problems||[]).map(f=>f.n):[]);
    const eligible=allShots().filter(h=>hasImage(h.key)&&!exclude.has(h.n));
    if(eligible.length<6)return toast(`Для Short нужно 6 кадров в проверенных сценах. Сейчас подходит ${eligible.length}.`);
    ask("Собрать Short?",`Студия создаст короткий ролик из готовых сцен. Язык: ${esc(CFG.voices[l]||l)}. Могут быть расходы на текст и озвучку. На YouTube ничего не отправится.`,"Собрать",async()=>{
      await post("shorts/"+l);toast("Сборка Short началась");
    });
  }
};
document.addEventListener("input",e=>{
  const t=e.target;
  if(t.id==="compareTitle")for(const b of document.querySelectorAll(".mockFeed b"))b.textContent=t.value;
  if(t.id==="filmSearch"){listQuery=t.value;filterFilms()}
  if(t.id==="sceneSearch"){sceneQuery=t.value;findScenes()}
  if(t.closest("#sheet")){
    if($("#urlRow")&&["url","name","query"].includes(t.name))editDraft[t.name]=t.value;
    if($("#urlRow"))draftIndicator();
    if(t.name==="t")editorHint();
    if($("#launchHint"))launchHint();
    if($("#lookHint")){
      syncLevels();
      for(const b of document.querySelectorAll(".looks button"))b.setAttribute("aria-pressed","false");
      $("#lookHint").textContent="Свои настройки";
    }
    if(t.name==="own"&&$("#titleCount"))$("#titleCount").textContent=t.value.length+" / 100";
  }
});
document.addEventListener("keydown",e=>{
  if($("#viewer").open){
    if(e.target.tagName==="VIDEO")return;
    if(e.key==="ArrowRight")stepViewer(1);
    if(e.key==="ArrowLeft")stepViewer(-1);
  } else if(!$("#sheet").open && !$("#login")&&!route().id&&!route().page && !e.ctrlKey&&!e.altKey&&!e.metaKey){
    if(e.key==="/"&&e.target.tagName!=="INPUT"&&LIST){e.preventDefault();if(!searchOpen)workspaceOps.search();else $("#filmSearch").focus()}
    if(e.key==="Escape"&&searchOpen)workspaceOps.search();
  }
});


const DO = {
  excerpts:Excerpts.open, cutDelete:Excerpts.remove,
  ...workspaceOps,
  stop: () => ask("Остановить команду?", "Рисование прервётся на текущем кадре, остальные этапы дойдут до конца. Готовое сохранится, потом можно продолжить.", "Остановить", () => post("autopilot/stop")),
  publish, titles, coverText, more,
  cover: async i => { await api(`projects/${P.id}/covers/${tubeLang()}/${i}`, "PUT", {}); await load(); },
  covers: () => post(`covers/${tubeLang()}`), makeSeo: () => post(`seo/${tubeLang()}`),
  thumb: () => CFG.image_usd ? ask("Нарисовать фон обложки?", `Это платно, около ${usd(CFG.image_usd)}.`, "Нарисовать", () => post("thumbnail")) : post("thumbnail"),
  copyFlow: async () => { await copy($("#flow")); },
  close: (_, b) => b.closest("dialog").close(),
  menu,
  pushOn: async () => { await enablePush(); if ($("#sheet").open) $("#sheet").close(); drawn = ""; draw(); },
  pushOff: async () => { await disablePush(); $("#sheet").close(); toast("Уведомления выключены"); },
  logout: async () => { await disablePush(); await api("mobile/logout", "POST"); location.reload(); },
  resume: launch,
  approve: v=>{
    const pid=P.id, a=P.autopilot||{};
    const continuing=a.state==="waiting" && P.auto && (a.need===v || a.need===(v==="script"?"facts":"frames"));
    const detail=continuing?"После утверждения автопилот продолжит работу"+(P.auto.paid?" с разрешёнными платными кадрами.":"."):"Утверждение сохранится до изменения материалов.";
    ask(v==="script"?"Утвердить сценарий?":"Утвердить кадры?",detail,"Утвердить",async()=>{
      if(P?.id!==pid || busy())throw Error("Дождитесь окончания работы");
      await DO.confirmApproval(v);
    });
  },
  confirmApproval: async v => {
    const target=P.id, mine=seq;
    await api(`projects/${target}/approve`, "POST", {what: v});
    if(mine!==seq||target!==P?.id)return;
    const a = P.autopilot || {};
    if (a.state == "waiting" && P.auto && (a.need == v || a.need == (v == "script" ? "facts" : "frames"))) { await start(P.auto); toast("Утверждено, команда продолжает"); go("now"); } else await load();
  },
  facts: () => post("facts"), fix: () => ask("Исправить реплики?", "Команда заменит неточные реплики исправленными по источникам.", "Исправить", () => post("facts/fix")),
  source: id => sheet(`<h2>Ваш источник</h2><label>Книга, статья или ссылка<input name="s" minlength="3" maxlength="300" required></label>${foot("Принять факт")}`, f => post("facts/accept", {id, source: f.get("s").trim()})),

  accept: k => post(`frames/${k}/accept`),
  redraw: k => ask("Перерисовать кадр?", CFG.image_usd ? `Это платно, около ${usd(CFG.image_usd)}. Прежний кадр будет заменён.` : "Прежний кадр будет заменён.", "Перерисовать", () => post(`shots/${k}/image`)),
  remove: () => ask("Удалить ролик?", `«${esc(P.name)}» удалится вместе с кадрами, озвучкой и видео. Вернуть его нельзя.`, "Удалить", async () => { await api("projects/" + P.id, "DELETE"); location.hash = ""; }),
  seo: async l => {
    const r = await fetch(file("output", `seo_${l}.txt`), {cache: "no-store"});
    if (!r.ok) throw new Error("Не удалось открыть текст");
    sheet(`<h2>Название и описание</h2><label>Текст для YouTube<textarea id="seo" readonly rows="12">${esc(await r.text())}</textarea></label>${foot("Скопировать")}`, async () => {
      await copy($("#seo"));
    });
  },
};
$("#sheet").addEventListener("cancel",e=>{if($("#sheet form[aria-busy]"))e.preventDefault()});
$("#sheet").addEventListener("close",e=>{if(!e.target.open)e.target.replaceChildren()});
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-do]");
  if (!b || b.disabled || b.closest('form[aria-busy="true"]')) return;
  b.disabled = true;
  try { await DO[b.dataset.do](b.dataset.v, b); } catch (x) { fail(x); }
  b.disabled = false;
});
document.addEventListener("toggle", e => { if (e.target.id == "log" && e.target.isConnected) logOpen = e.target.open; }, true);
$("#viewer").addEventListener("close", e => { if(!e.target.open)e.target.innerHTML = ""; });      // клип не должен играть дальше
addEventListener("hashchange", show);
document.addEventListener("visibilitychange", () => { if (document.hidden) clearTimeout(timer); else if (!$("#login")) load(); });
addEventListener("online", () => { if (!$("#login")) load(); });

/* «Поделиться» из YouTube на Android */
function shared() {
  const q = new URLSearchParams(location.search), all = [q.get("url"), q.get("text")].join(" ");
  if (!location.search) return;
  if ($("#login")) return;                       // после входа вызовется снова
  history.replaceState(null, "", "/m/" + location.hash);
  const m = all.match(/https?:\/\/(?:www\.|m\.)?(?:youtube\.com|youtu\.be)\/[^\s]+/);
  if (m) newFilm(m[0], (q.get("title") || "").slice(0, 120)); else toast("В этом сообщении нет ссылки на YouTube");
}
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/m/sw.js").catch(() => {});
  navigator.serviceWorker.addEventListener("message", e => {        // нажали на уведомление при открытой программе
    if (!/^#[a-f0-9]{8}(\/\w+)?$/.test(e.data.go || "")) return;
    if (location.hash == e.data.go) load(); else location.hash = e.data.go;
  });
}
show().then(() => { shared(); if (!$("#login")) syncPush(); });
