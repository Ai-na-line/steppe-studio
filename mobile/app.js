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

let CFG = null, P = null, LIST = null, tab = "now", onlyBad = false, scriptEn = false, logOpen = false, timer = 0, seq = 0, drawn = "", TUBE = null, pubLang = "", parts = {};

class Offline extends Error {}
class Locked extends Error {}
async function api(path, method = "GET", body) {
  let r;
  try {
    r = await fetch("/api/" + path, {method, headers: {"X-Studio-App": "1", ...(body ? {"Content-Type": "application/json"} : {})}, body: body && JSON.stringify(body)});
  } catch { $("#offline").hidden = false; throw new Offline("Нет связи со студией"); }
  $("#offline").hidden = true;
  const j = await r.json().catch(() => ({}));
  if (r.status == 401 && path != "mobile/login") throw new Locked("Нужно войти");
  if (!r.ok) throw new Error(typeof j.detail == "string" ? j.detail : r.status >= 500 ? "Студия не отвечает, попробуйте ещё раз" : "Проверьте введённые данные");
  return j;
}
let toastTimer;
function hush() { const t = $("#toast"); clearTimeout(toastTimer); t.classList.remove("on"); if (t.hidePopover) t.hidePopover(); }
function toast(text) {      // popover показывает сообщение поверх открытого окна
  const t = $("#toast"); hush(); t.textContent = text; t.classList.add("on"); if (t.showPopover) t.showPopover();
  toastTimer = setTimeout(hush, 6000);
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
let queueData;
function route() {
  if (["#clips","#costs"].includes(location.hash)) return {page:location.hash.slice(1)};
  const m = location.hash.match(/^#([a-f0-9]{8})(?:\/(\w+))?$/);
  return m ? {id: m[1], tab: TABS.some(t => t[0] == m[2]) ? m[2] : "now"} : {id: null};
}
async function show() {
  clearTimeout(timer);
  const mine = ++seq, r = route();
  for (const d of ["#sheet", "#viewer"]) if ($(d).open) $(d).close();
  if (r.id && P && P.id == r.id) { tab = r.tab; drawn = ""; draw(); scrollTo(0, 0); }
  else { P = null; drawn = ""; tab = r.tab || "now"; $("#tabs").hidden = true; $("#head").innerHTML = "<h1>Steppe Studio</h1>"; $("#main").innerHTML = `<p class="mute">Загружаю…</p>`; }
  await load(mine);
}
async function load(mine = seq) {
  clearTimeout(timer);
  const r = route();
  try {
    if (!CFG) CFG = await api("config");
    const data = await api(r.page==="clips" ? "clip-queue" : r.id ? "projects/" + r.id : "projects");
    if (mine != seq) return;
    if (r.page==="clips") queueData=data; else if (r.id) P = data; else LIST = data;
    if (r.id && tab == "video" && !(TUBE && TUBE.channel)) TUBE = await api("youtube");
    if (mine != seq) return;
    draw();
  } catch (e) {
    if (mine != seq) return;
    if (e instanceof Locked) return login();
    if (!drawn) $("#main").innerHTML = `<p>${esc(e.message)}</p><button data-do="retry">Попробовать снова</button> <button class="quiet" data-do="home">К списку</button>`;
  }
  if (mine == seq && !document.hidden) timer = setTimeout(load, r.id && P && busy() ? 4000 : 12000);
}
function part(sel, html) {      // обновить только изменившуюся часть: видео не прерывается, пока грузится публикация
  if (parts[sel] == html) return;
  const box = $(sel);
  if ([...box.querySelectorAll("video")].some(v => !v.paused)) return;
  const x = (box.querySelector(".covers") || {}).scrollLeft;
  parts[sel] = html; box.innerHTML = html;
  if (x) box.querySelector(".covers")?.scrollTo(x, 0);
}
function draw() {
  const state = JSON.stringify([route().page, route().page==="clips"?queueData:null, tab, onlyBad, scriptEn, P || LIST, TUBE, pubLang, pushOn]);
  if (state == drawn) return;
  const same = drawn && P && tab == "video" && $("#films");
  drawn = state;
  if (!P) return drawList();
  $("#head").innerHTML = `<button class="icon" data-do="home" aria-label="К списку роликов">${svg("M15 5l-7 7 7 7")}</button><h1>${esc(P.name)}</h1>`;
  $("#tabs").setAttribute("aria-label","Разделы ролика");
  $("#tabs").hidden = false;
  const mark = {script: (P.fact_problems || []).length && P.script && P.fact_gate, frames: badFrames().length};
  $("#tabs").innerHTML = TABS.map(([k, t, d]) => `<button data-do="tab" data-v="${k}" class="${mark[k] ? "dot" : ""}" ${k == tab ? 'aria-current="page"' : ""}>${svg(d)}${t}</button>`).join("");
  if (tab != "video") { $("#main").innerHTML = {now: vNow, script: vScript, frames: vFrames}[tab](); return; }
  if (!same) { parts = {}; $("#main").innerHTML = `<div id="films"></div><div id="pub"></div>`; }
  part("#films", vVideo()); part("#pub", vPub());
}

/* ---------- список ---------- */
let listFilter = "all", listQuery = "";
function bucket(p) {
  const a = p.autopilot?.state, s = Object.values(p.status || {}).map(x=>x.state);
  if (["waiting","error"].includes(a) || s.some(v=>v==="error"||v==="waiting")) return "review";
  if (a==="running" || p.running?.length || s.includes("running")) return "active";
  return p.status?.montage?.state==="done" ? "ready" : "draft";
}
function filterFilms(){
  const query=listQuery.trim().toLocaleLowerCase("ru");
  let visible=0;
  for(const row of document.querySelectorAll(".film")){
    row.hidden=(listFilter!=="all" && row.dataset.group!==listFilter) ||
      !row.querySelector("b").textContent.toLocaleLowerCase("ru").includes(query);
    if(!row.hidden) visible++;
  }
  $("#emptySearch").hidden=!!visible || !LIST.length;
  for (const b of document.querySelectorAll(".filters button,.summary button")) b.setAttribute("aria-pressed",String(b.dataset.v===listFilter));
}
document.addEventListener("input",e=>{
  if(e.target.id==="filmSearch"){listQuery=e.target.value;filterFilms()}
});
const panorama=`<svg viewBox="0 0 900 240" preserveAspectRatio="xMaxYMid slice" aria-hidden="true"><defs>
<linearGradient id="sky" x2="0" y2="1"><stop stop-color="#743d44"/><stop offset=".54" stop-color="#ff995b"/><stop offset="1" stop-color="#f7ba74"/></linearGradient>
<radialGradient id="halo"><stop stop-color="#fff7bf" stop-opacity=".8"/><stop offset="1" stop-color="#ffa559" stop-opacity="0"/></radialGradient>
</defs><path fill="url(#sky)" d="M0 0H900V240H0z"/><circle fill="url(#halo)" cx="688" cy="107" r="165"/><circle fill="#ffe1a0" cx="688" cy="107" r="58"/>
<path fill="#ffc68c" opacity=".38" d="M350 76l162-7 83 4-125 3zM700 95l146-7 54 3-58 1zM479 92l110-7 44 2z"/>
<path fill="#c56748" d="M0 140L390 70l55 30 49-6 38 14 25-7 42 16 44 4 23-10 28 4 44-18 25 6 51-26 27 9 59-36v190H0z"/>
<path fill="#99483d" d="M0 148L320 82l110 16 76 20 65 3 60 21 94-10 81-28 40 2 54-21v155H0z"/>
<path fill="#75383a" d="M0 166Q260 41 578 143T900 117V240H0z"/>
<path fill="#522d34" d="M0 170Q420 211 641 162T900 122v118H0z"/>
<path fill="#37252f" d="M0 127Q390 92 672 192L900 232V240H0z"/>
<path fill="#201c24" d="M0 236Q349 254 630 202T900 170V240H0z"/>
<g fill="none" stroke="#442529" stroke-width="2.4" stroke-linecap="round"><path d="M552 50q11-1 16 6 5-10 16-11m-62 20q7 0 11 4 3-6 11-7m49-29q6-1 9 3 4-5 9-5"/></g></svg>`;
function drawQueue(q) {
  const films=q.films.slice().sort((a,b)=>Number(b.on)-Number(a.on));
  $("#main").innerHTML=`<section class="land">${panorama}<small>ОЧЕРЕДЬ КЛИПОВ</small>
    <h2>${plural(q.left,"сцена","сцены","сцен")}</h2>Сегодня готово · ${q.today}</section>
    <h2>По проектам</h2>
    ${films.map(f=>`<button class="film" data-do="open" data-v="${f.id}/frames">
      <em>${f.have}/${f.total}</em><b>${esc(f.name)}</b>
      <span>${f.on?"В очереди · "+f.left:"Вне очереди"}${f.bad.length?" · Проверить: "+f.bad.length:""}</span>
      <progress aria-label="Клипы готовы" value="${f.have}" max="${f.total||1}"></progress></button>`).join("")||'<p class="mute">Пока нет проектов с клипами.</p>'}`;
}
function drawCosts(){
  const total=LIST.reduce((s,p)=>s+(p.spent_usd||0),0);
  $("#main").innerHTML=`<section class="land">${panorama}<small>РАСХОДЫ ПО ЖУРНАЛУ</small><h2>${usd(total)}</h2>Все проекты</section>
    <p class="mute">Оценка по последним 400 записям каждого проекта. Фактические списания могут отличаться.</p>
    ${LIST.slice().sort((a,b)=>b.spent_usd-a.spent_usd).map(p=>`<button class="film" data-do="open" data-v="${p.id}"><em>${usd(p.spent_usd)}</em><b>${esc(p.name)}</b></button>`).join("")||"Нет проектов"}`;
}
function drawList() {
  const page=route().page || "projects";
  const nav=$("#tabs");
  nav.hidden=false;
  nav.setAttribute("aria-label","Студия");
  nav.innerHTML=[
    ["projects","Проекты","M3 6h7l2 2h9v12H3z"],
    ["clips","Клипы","M3 5h18v14H3zM10 9l5 3-5 3z"],
    ["costs","Расходы","M4 20V10m8 10V4m8 16v-7"]
  ].map(([k,t,d])=>`<button data-do="section" data-v="${k}" ${k===page?'aria-current="page"':""}>${svg(d)}${t}</button>`).join("");
  $("#head").innerHTML = `<span class="brand" aria-hidden="true"></span><h1>Steppe Studio</h1><button class="icon" data-do="menu" aria-label="Меню">${svg("M4 7h16M4 12h16M4 17h16")}</button>`;
  if(page==="clips") return drawQueue(queueData);
  if(page==="costs") return drawCosts();
  const rank = p => ["review","active","draft","ready"].indexOf(bucket(p));
  const rows = LIST.slice().sort((a, b) => rank(a) - rank(b)).map(p => {
    const st = STAGES.map(([k]) => ((p.status || {})[k] || {state: "todo"}).state), a = p.autopilot || {}, n = st.filter(s => s == "done").length;
    const run = STAGES.find((_, i) => st[i] == "running"), bad = STAGES.find((_, i) => st[i] == "error");
    const wait = STAGES.find((_,i)=>st[i]==="waiting");
    const [cls, txt] = a.state == "waiting" ? ["you", cap(a.msg)] : a.state == "running" ? ["run", cap(a.msg)] : run ? ["run", run[1] + ": идёт работа"] : a.state == "error" ? ["bad", cap(a.msg)] : a.state == "stopped" ? ["", "Остановлено вами"] : bad ? ["bad", bad[1] + ": ошибка"] : wait ? ["you", wait[1]+": требуется решение"] : ["", st[6] == "done" ? "Видео готово" : `Готово ${n} из 7 этапов`];
    return `<button class="film" data-group="${bucket(p)}" data-do="open" data-v="${p.id}"><em>${n}/7</em><b>${esc(p.name)}</b><span class="${cls}">${esc(txt)}${p.spent_usd ? ` · ${usd(p.spent_usd)}` : ""}</span><div class="bar" aria-hidden="true">${st.map(s => `<i class="${s}"></i>`).join("")}</div></button>`;
  }).join("");
  const focus=document.activeElement?.id==="filmSearch", pos=focus?document.activeElement.selectionStart:0;
  const count=k=>LIST.filter(p=>bucket(p)===k).length;
  $("#main").innerHTML = `<section class="land">${panorama}<small>МОЯ СТУДИЯ</small>
  <h2>${plural(LIST.length,"ролик","ролика","роликов")}</h2>
  <button data-do="new">＋ Новый ролик</button></section>
  <div class="summary">${[["review","Проверить"],["active","В работе"],["ready","Готовы"]].map(([k,t])=>`<button data-do="summary" data-v="${k}"><strong>${count(k)}</strong>${t}</button>`).join("")}</div>
  <input type="search" id="filmSearch" placeholder="Поиск по названию" aria-label="Поиск по названию" value="${esc(listQuery)}">
  <div class="filters">${[["all","Все"],["draft","Черновики"]].map(([k,t])=>`<button data-do="listFilter" data-v="${k}">${t}${k==="all"?" "+LIST.length:" "+count(k)}</button>`).join("")}</div>
  ${rows || '<p class="mute">Начните с темы или ссылки на YouTube.</p>'}
  <p id="emptySearch" hidden>Нет совпадений. <button class="text" data-do="resetList">Сбросить</button></p>`;
  filterFilms();
  if(focus){$("#filmSearch").focus({preventScroll:true});$("#filmSearch").setSelectionRange(pos,pos)}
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
    cls = "you"; title = "Нужно ваше решение"; note = cap(a.msg.replace(/^ждёт вас: /, ""));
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
  else { title = "Команда готова начать"; note = P.video ? "Образец: " + (P.video.title || P.video.url) : "Образец команда найдёт на YouTube сама."; buttons = start("Запустить команду"); }
  return `<section class="now ${cls}"><strong>${title}</strong>${note ? `<p>${esc(note)}</p>` : ""}<div class="mute">Потрачено ${usd(P.spent_usd)}</div>${buttons ? `<div class="row">${buttons}</div>` : ""}</section>
  <h2 class="stageTitle">Этапы <span>${STAGES.filter(([k])=>S[k].state==="done").length} / 7</span></h2><ul class="steps">${STAGES.map(([k, t]) => `<li class="${S[k].state}"><span>${t}</span><span class="mute">${esc(S[k].msg || ({todo: "ещё не начат", done: "готово", running: "идёт работа", error: "ошибка", waiting: "ждёт"})[S[k].state])}</span></li>`).join("")}</ul>
  <details id="log" ${logOpen ? "open" : ""}><summary>Журнал</summary><pre>${esc((P.log || []).slice().reverse().join("\n")) || "Пока пусто"}</pre></details>
  <button class="text err" data-do="remove">Удалить ролик</button>`;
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
  if (!s) return `<h2>Сценария ещё нет</h2><p class="mute">Он появится здесь, когда команда его напишет.</p>`;
  const rv = P.review, bad = P.fact_problems || [], ids = new Set(bad.map(b => b.id).filter(Boolean)), claims = ((P.facts || {}).claims || []).filter(c => ids.has(c.id));
  const unseen = [...new Set(bad.filter(b => b.why == "не проверена").map(b => b.n))], cites = [...new Set(bad.filter(b => b.cite).map(b => b.n))], fixes = Object.keys((P.facts || {}).fixes || {}).filter(n => claims.some(c => c.n == n));
  const dis = busy() ? "disabled" : "";
  let ch = "";
  return `<h2>${esc(s.title_ru || s.title)}</h2>${s.title_ru ? `<p class="mute">${esc(s.title)}</p>` : ""}
  <p class="mute">${plural(s.scenes.length, "сцена", "сцены", "сцен")}, около ${Math.max(1, Math.round((s.est_seconds || 0) / 60))} мин${rv ? `. Оценка редактора ${esc(rv.score)} из 10` : ""}</p>
  ${rv && rv.verdict ? `<p>${esc(rv.verdict)}</p>` : ""}
  ${bad.length && P.fact_gate ? `<h2>Факты требуют внимания</h2>
    ${unseen.length ? `<p>Не проверены сцены: ${unseen.join(", ")}.</p><button class="quiet" data-do="facts" ${dis}>Проверить историю</button>` : ""}
    ${cites.length ? `<p>Цитаты в сценах ${cites.join(", ")} сверяются на компьютере.</p>` : ""}
    ${fixes.length ? `<button class="wide" data-do="fix" ${dis}>Исправить по источникам</button>` : ""}
    ${claims.map(c => `<div class="fact"><p><span class="err">${VERDICT[c.verdict] || esc(c.verdict)}</span>, сцена ${c.n}: ${esc(c.claim)}</p><div class="mute">${esc(c.note)}</div><button class="text" data-do="source" data-v="${esc(c.id)}" ${dis}>У меня есть источник</button></div>`).join("")}` : ""}
  ${has ? `<div class="seg"><button data-do="scriptLang" data-v="" aria-pressed="${inRu}">По-русски</button><button data-do="scriptLang" data-v="1" aria-pressed="${!inRu}">English</button></div>
    <p class="mute">${inRu ? "Читайте и правьте на русском. После утверждения студия перенесёт ваши правки в английский текст." : "Этот текст прочитает диктор."}</p>` : `<p class="mute">Русского текста пока нет, он появится, когда сценарий будет ждать утверждения.</p>`}
  ${s.scenes.map(c => `${c.chapter && c.chapter != ch ? `<p class="chapter">${esc((ch = c.chapter, inRu && ru.chapters[ch] || ch))}</p>` : ""}<div class="scene"><b>${c.n}</b><p>${esc(inRu && ruText(c) || c.narration)}${ru.edited.includes(c.n) ? `<span class="mute"><br>${inRu ? "Ваша правка" : "Здесь есть ваша русская правка, перевод будет после утверждения"}</span>` : ""}</p>${c.cite ? "<span></span>" : `<button class="icon" data-do="edit" data-v="${c.n}" aria-label="Изменить сцену ${c.n}" ${dis}>${svg("M4 20l1-5L16 4l4 4L9 19z")}</button>`}</div>`).join("")}
  <div class="row">${approveBox("script", "Утвердить сценарий")}</div>`;
}

/* ---------- кадры ---------- */
const shotName = h => `Сцена ${h.n}${h.i ? `, план ${h.i + 1}` : ""}`;
function vFrames() {
  const all = allShots(), have = all.filter(h => hasImage(h.key) || clipOf(h.key)), bad = badFrames();
  if (!have.length) return `<h2>Кадров ещё нет</h2><p class="mute">Они появятся здесь по мере рисования.</p>`;
  const list = onlyBad && bad.length ? have.filter(h => bad.includes(h.key)) : have, stale = P.stale_shots || [], dis = busy() ? "disabled" : "";
  return `<p class="mute">Готово ${have.length} из ${all.length}${P.clips.length ? `, клипов ${P.clips.length}` : ""}</p>
  ${bad.length ? `<div class="seg"><button data-do="filter" data-v="" aria-pressed="${!onlyBad}">Все</button><button data-do="filter" data-v="1" aria-pressed="${onlyBad}">С ошибками: ${bad.length}</button></div>` : ""}
  ${list.map(h => { const f = (P.frames || {})[h.key], flaw = bad.includes(h.key), name = shotName(h), clip = clipOf(h.key);
    return `<article class="shot ${flaw ? "flaw" : ""}"><button class="pic" data-do="view" data-v="${h.key}" aria-label="${name}: открыть ${clip ? "клип" : "кадр"}">${hasImage(h.key) ? `<img loading="lazy" decoding="async" alt="" src="/api/projects/${P.id}/preview/${h.key}.png${ver(`images/${h.key}.png`)}">` : "Ваш клип"}</button>
    <p><b>${name}</b>${clip ? ` <span class="ok">есть клип</span>` : ""}${stale.includes(h.key) ? ` <span class="err">устарел: текст сцены изменился</span>` : ""}</p><p class="mute">${esc(h.beat || h.text)}</p>
    ${flaw ? `<p class="err">${esc((f.problems || []).map(q => q.what).join("; ") || "Контролёр нашёл ошибку")}</p>` : ""}
    <div class="row">${flaw ? `<button class="quiet" data-do="accept" data-v="${h.key}" ${dis}>Кадр годится</button>` : ""}<button class="quiet" data-do="redraw" data-v="${h.key}" ${dis}>Перерисовать</button><button class="quiet" data-do="more" data-v="${h.key}">Клип</button></div></article>`; }).join("")}
  ${bad.length ? `<p class="mute">Чтобы утвердить кадры, сначала примите или перерисуйте кадры с ошибками.</p>` : approveBox("images", "Утвердить кадры")}`;
}

/* ---------- видео ---------- */
function vVideo() {
  const lang = f => f.replace(/^video_|\.mp4$/g, ""), sh = P.shorts || [];
  if (!P.outputs.length && !sh.length) return `<h2>Видео ещё не собрано</h2><p class="mute">Готовый ролик появится здесь после монтажа.</p>`;
  return P.outputs.map(o => { const l = lang(o), u = file("output", o) + ver("output/" + o);
    return `<h2>${esc(CFG.voices[l] || l)}</h2><video controls playsinline preload="metadata" src="${u}"></video><div class="row"><a class="btn quiet" href="${u}" download="${esc(P.name)} ${esc(l)}.mp4">Скачать видео</a>${P.seo_files.includes(`seo_${l}.txt`) ? `<button class="quiet" data-do="seo" data-v="${esc(l)}">Название и описание</button>` : ""}</div>`; }).join("")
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
  if (!TUBE.channel) return "Канал ещё не подключён. Это делается один раз в полной версии, лучше на компьютере: ролик → «Публикатор».";
  return "";
}
function vPub() {
  if (!P.outputs.length) return "";
  const y = P.youtube || {}, l = tubeLang(), ls = outLangs(), cv = (P.covers || {})[l], ts = (((P.pack || {})[l] || {}).titles || []), m = P.status.montage, dis = busy() ? "disabled" : "", why = pubBlock(l), n = m.msg || "";
  return `<h2>Публикация на YouTube</h2>
  ${m.state == "running" ? `<p class="run" role="status">${esc(cap(n))}</p>` : m.state == "error" ? `<p class="err">${esc(n)}</p>` : ""}
  ${y.id ? `<p>Ролик загружен: <a href="https://youtu.be/${esc(y.id)}" target="_blank" rel="noopener">youtu.be/${esc(y.id)}</a></p>${(y.warn || []).map(w => `<p class="err">${esc(cap(w))}</p>`).join("")}`
    : ls.length > 1 ? `<label>Какое видео<select id="pubLang">${ls.map(k => `<option value="${esc(k)}" ${k == l ? "selected" : ""}>${esc(CFG.voices[k] || k)}</option>`).join("")}</select></label>` : ""}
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
    if (privacy == "schedule" && !(at - Date.now() > 16 * 6e4)) { toast("Выберите время хотя бы на 20 минут позже текущего"); return false; }
    return send({privacy, at: privacy == "schedule" ? at.toISOString().slice(0, 19) + "Z" : "", langs: f.get("tr") ? others : [], ai: !!f.get("ai")});
  });
}
function titles() {
  const l = tubeLang(), ts = P.pack[l].titles;
  sheet(`<h2>Название</h2>${ts.map((t, i) => `<label class="check top"><input type="radio" name="t" value="${i}" ${i ? "" : "checked"}><span>${esc(t.title)}${t.notes.map(n => `<small>${esc(n)}</small>`).join("")}</span></label>`).join("")}
  <label>Или своё, лучше до 60 знаков<input name="own" maxlength="100"></label>${foot("Сохранить")}`, async f => {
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
  const h = allShots().find(x => x.key == k), id = P.id, {prompt} = await api(`projects/${id}/shots/${k}/prompt`), off = busy();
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
  d.innerHTML = `<form method="dialog">${html}</form>`;
  const form = d.querySelector("form");
  form.onsubmit = async e => {
    e.preventDefault();
    const b = form.querySelector("[type=submit]"); b.disabled = true;
    try { if (await submit(new FormData(form)) !== false) d.close(); } catch (x) { if (x instanceof Locked) d.close(); fail(x); }
    b.disabled = false;
  };
  if (!d.open) d.showModal();
}
const foot = (t, cls = "") => `<div class="row"><button type="button" class="quiet" data-do="close">Отмена</button><button type="submit" class="${cls}">${t}</button></div>`;
const ask = (title, text, yes, fn) => sheet(`<h2>${title}</h2><p>${text}</p>${foot(yes)}`, fn);

function login() {
  clearTimeout(timer); seq++; P = null; drawn = "";
  for (const d of ["#sheet", "#viewer"]) if ($(d).open) $(d).close();
  $("#tabs").hidden = true; $("#head").innerHTML = "<h1>Steppe Studio</h1>";
  $("#main").innerHTML = `<h2>Вход</h2><p class="mute">Имя и пароль те же, что у студии на компьютере.</p><form id="login"><label>Имя<input name="user" autocomplete="username" autocapitalize="none" autocorrect="off" required></label><label>Пароль<input name="password" type="password" autocomplete="current-password" required></label><div class="row"><button type="submit">Войти</button></div></form>`;
  $("#login").onsubmit = async e => {
    e.preventDefault(); const f = new FormData(e.target), b = e.target.querySelector("button"); b.disabled = true;
    try { await api("mobile/login", "POST", {user: f.get("user"), password: f.get("password")}); hush(); await show(); shared(); syncPush(); } catch (x) { toast(x.message); b.disabled = false; }
  };
}
function newFilm(url = "", title = "") {
  sheet(`<h2>Новый ролик</h2><label>Ссылка на ролик-образец<input name="url" type="url" inputmode="url" placeholder="https://youtu.be/…" value="${esc(url)}"></label>
  <label>Название<input name="name" maxlength="120" value="${esc(title)}" placeholder="Битва на Калке"></label>
  <label>Что искать на YouTube, если ссылки нет<input name="query" maxlength="200" placeholder="Battle of Kalka 1223"></label>${foot("Создать")}`, async f => {
    const u = f.get("url").trim(), name = f.get("name").trim(), query = f.get("query").trim();
    if (!u && !(name && query)) { toast("Вставьте ссылку или заполните название и запрос"); return false; }
    const p = u ? await api("take", "POST", {url: u, title: name}) : await api("projects", "POST", {name, query});
    $("#sheet").close(); location.hash = p.id;
  });
}
function launch() {
  const o = P.auto || {}, langs = o.langs || ["en"], paid = CFG.image_usd > 0;
  sheet(`<h2>Запуск команды</h2><p class="mute">Готовые этапы команда пропустит.</p>
  ${P.script ? "" : `<label>Длина, минут<input name="minutes" type="number" inputmode="numeric" min="2" max="30" value="${o.minutes || 8}" required></label>`}
  <label>Планов на сцену<input name="shots" type="number" inputmode="numeric" min="1" max="5" value="${o.shots || 3}" required></label>
  <p class="mute">Языки озвучки. Для автодубляжа YouTube оставьте один английский</p>${Object.entries(CFG.voices).map(([k, v]) => `<label class="check"><input type="checkbox" name="langs" value="${k}" ${langs.includes(k) ? "checked" : ""}>${esc(v)}</label>`).join("")}
  <p class="mute">Решения</p><label class="check"><input type="checkbox" name="approve" ${o.approve === false ? "" : "checked"}>Ждать, пока я утвержу сценарий и кадры</label>
  ${paid ? `<label class="check"><input type="checkbox" name="paid" ${o.paid ? "checked" : ""}>Разрешить платные кадры, около ${usd(CFG.image_usd)} за кадр</label>
  <label>Предел расходов на весь ролик, $<input name="max" type="number" inputmode="decimal" min="0" max="200" step="0.5" value="${o.max_usd ?? 5}" required></label>` : ""}${foot("Запустить")}`, async f => {
    const l = f.getAll("langs");
    if (!l.length) { toast("Выберите хотя бы один язык"); return false; }
    await start({minutes: +(f.get("minutes") || o.minutes || 8), shots: +f.get("shots"), langs: l, approve: !!f.get("approve"), paid: paid ? !!f.get("paid") : true, max_usd: +(f.get("max") || 0)});
    go("now");
  });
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
function view(k) {
  const v = $("#viewer");
  const clip = clipOf(k), isPic = clip && /\.(png|jpe?g|webp)$/i.test(clip);
  v.innerHTML = `<div class="pan">${clip && !isPic ? `<video controls playsinline src="${file("clips", clip)}${ver("clips/" + clip)}"></video>` : `<img alt="Кадр ${k}" src="${clip ? file("clips", clip) + ver("clips/" + clip) : file("images", k + ".png") + ver(`images/${k}.png`)}">`}</div><div class="foot"><button class="wide quiet" data-do="close">Закрыть</button></div>`;
  if (v.querySelector("img")) v.querySelector(".pan").onclick = e => e.currentTarget.classList.toggle("zoom");
  v.showModal();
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
  try { await subscribe(false); drawn = ""; if (LIST || P) draw(); } catch {}
}
function menu() {
  const why = pushHint();
  sheet(`<h2>Уведомления</h2><p class="mute">${why || (pushOn ? "Включены. Студия сообщит, когда нужно ваше решение, ролик готов или работа остановилась." : "Студия сообщит, когда нужно ваше решение, ролик готов или работа остановилась.")}</p>
  ${why ? "" : `<button type="button" class="wide ${pushOn ? "quiet" : ""}" data-do="${pushOn ? "pushOff" : "pushOn"}">${pushOn ? "Выключить уведомления" : "Включить уведомления"}</button>`}
  <h2>Студия</h2><p class="mute">Версия ${esc(CFG.version)}</p><div class="row"><a class="btn quiet" href="/">Полная версия</a><button type="button" class="quiet" data-do="logout">Выйти</button></div><div class="row"><button type="submit" class="quiet">Закрыть</button></div>`, () => {});
}

async function copy(t) {
  if (navigator.clipboard) await navigator.clipboard.writeText(t.value); else { t.select(); document.execCommand("copy"); }
  toast("Скопировано");
}

/* ---------- нажатия ---------- */
const DO = {
  section: v=>{location.hash=v==="projects"?"":v},
  summary: v=>{if(listFilter===v)v="all";listQuery="";$("#filmSearch").value="";listFilter=v;filterFilms();$(".filters").scrollIntoView({block:"nearest"})},
  listFilter: v=>{listFilter=v;filterFilms()},
  resetList: ()=>{listFilter="all";listQuery="";$("#filmSearch").value="";filterFilms()},
  home: () => { location.hash = ""; }, retry: show, open: v => { location.hash = v; }, tab: go, "new": () => newFilm(), launch,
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
  resume: () => P.auto ? start(P.auto) : launch(),
  approve: async v => {
    await api(`projects/${P.id}/approve`, "POST", {what: v});
    const a = P.autopilot || {};
    if (a.state == "waiting" && P.auto && (a.need == v || a.need == (v == "script" ? "facts" : "frames"))) { await start(P.auto); toast("Утверждено, команда продолжает"); go("now"); } else await load();
  },
  facts: () => post("facts"), fix: () => ask("Исправить реплики?", "Команда заменит неточные реплики исправленными по источникам.", "Исправить", () => post("facts/fix")),
  source: id => sheet(`<h2>Ваш источник</h2><label>Книга, статья или ссылка<input name="s" minlength="3" maxlength="300" required></label>${foot("Принять факт")}`, f => post("facts/accept", {id, source: f.get("s").trim()})),
  edit: editScene, scriptLang: v => { scriptEn = !!v; draw(); }, view, filter: v => { onlyBad = !!v; draw(); },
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
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-do]");
  if (!b || b.disabled) return;
  b.disabled = true;
  try { await DO[b.dataset.do](b.dataset.v, b); } catch (x) { fail(x); }
  b.disabled = false;
});
document.addEventListener("toggle", e => { if (e.target.id == "log") logOpen = e.target.open; }, true);
$("#viewer").addEventListener("close", e => { e.target.innerHTML = ""; });      // клип не должен играть дальше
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
