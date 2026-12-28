"use strict";
/* Steppe Studio на телефоне: пульт к студии. Вся работа идёт на сервере, здесь только просмотр и решения. */
const STAGES = [["search", "Поиск"], ["summary", "Сводка"], ["script", "Сценарий"], ["images", "Кадры"], ["scenes", "Анимация"], ["voice", "Озвучка"], ["montage", "Монтаж"]];
const TABS = [["now", "Ход", "M4 6h16M4 12h16M4 18h10"], ["script", "Сценарий", "M6 3h9l4 4v14H6zM9 11h7M9 15h7"], ["frames", "Кадры", "M3 5h18v14H3zM3 16l5-5 4 4 3-3 6 5"], ["video", "Видео", "M7 4l13 8-13 8z"]];
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const svg = d => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
const usd = n => "$" + Number(n || 0).toFixed(2);
const pad = n => String(n).padStart(3, "0");
const plural = (n, a, b, c) => n + " " + (n % 10 == 1 && n % 100 != 11 ? a : n % 10 > 1 && n % 10 < 5 && (n % 100 < 10 || n % 100 > 20) ? b : c);

let CFG = null, P = null, LIST = null, tab = "now", onlyBad = false, logOpen = false, timer = 0, seq = 0, drawn = "";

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
const shotsOf = c => [{beat: ""}, ...(c.shots || [])].map((h, i) => ({beat: h.beat, n: c.n, i, key: i ? `${pad(c.n)}_${i + 1}` : pad(c.n), text: c.narration}));
const allShots = () => P.script ? P.script.scenes.flatMap(shotsOf) : [];
const busy = () => (P.running || []).length > 0 || (P.autopilot || {}).state == "running";
const badFrames = () => Object.entries(P.frames || {}).filter(([, r]) => r.bad && !r.accepted).map(([k]) => k);
const hasImage = k => P.images.includes(k + ".png");
const file = (dir, name) => `/files/${P.id}/${dir}/${encodeURIComponent(name)}`;

/* ---------- переходы ---------- */
function route() {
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
    const data = await api(r.id ? "projects/" + r.id : "projects");
    if (mine != seq) return;
    if (r.id) P = data; else LIST = data;
    draw();
  } catch (e) {
    if (mine != seq) return;
    if (e instanceof Locked) return login();
    if (!drawn) $("#main").innerHTML = `<p>${esc(e.message)}</p><button data-do="retry">Попробовать снова</button> <button class="quiet" data-do="home">К списку</button>`;
  }
  if (mine == seq && !document.hidden) timer = setTimeout(load, r.id && P && busy() ? 4000 : 12000);
}
function draw() {
  const video = [...document.querySelectorAll("main video")].some(v => !v.paused || v.currentTime > 0);
  const state = JSON.stringify([tab, onlyBad, P || LIST]);
  if (state == drawn || (drawn && video && P && tab == "video")) return;   // не прерывать просмотр
  drawn = state;
  if (!P) return drawList();
  $("#head").innerHTML = `<button class="icon" data-do="home" aria-label="К списку роликов">${svg("M15 5l-7 7 7 7")}</button><h1>${esc(P.name)}</h1>`;
  $("#tabs").hidden = false;
  const mark = {script: (P.fact_problems || []).length && P.script && P.fact_gate, frames: badFrames().length};
  $("#tabs").innerHTML = TABS.map(([k, t, d]) => `<button data-do="tab" data-v="${k}" class="${mark[k] ? "dot" : ""}" ${k == tab ? 'aria-current="page"' : ""}>${svg(d)}${t}</button>`).join("");
  $("#main").innerHTML = {now: vNow, script: vScript, frames: vFrames, video: vVideo}[tab]();
}

/* ---------- список ---------- */
function drawList() {
  $("#tabs").hidden = true;
  $("#head").innerHTML = `<h1>Steppe Studio</h1><button class="icon" data-do="menu" aria-label="Меню">${svg("M4 7h16M4 12h16M4 17h16")}</button>`;
  const rank = p => (p.autopilot || {}).state == "waiting" ? 0 : (p.autopilot || {}).state == "running" ? 1 : 2;
  const rows = LIST.slice().sort((a, b) => rank(a) - rank(b)).map(p => {
    const st = STAGES.map(([k]) => ((p.status || {})[k] || {state: "todo"}).state), a = p.autopilot || {}, n = st.filter(s => s == "done").length;
    const run = STAGES.find((_, i) => st[i] == "running"), bad = STAGES.find((_, i) => st[i] == "error");
    const [cls, txt] = a.state == "waiting" ? ["you", cap(a.msg)] : a.state == "running" ? ["run", cap(a.msg)] : run ? ["run", run[1] + ": идёт работа"] : a.state == "error" ? ["bad", cap(a.msg)] : bad ? ["bad", bad[1] + ": ошибка"] : ["", st[6] == "done" ? "Видео готово" : `Готово ${n} из 7 этапов`];
    return `<button class="film" data-do="open" data-v="${p.id}"><b>${esc(p.name)}</b><span class="${cls}">${esc(txt)}${p.spent_usd ? ` · ${usd(p.spent_usd)}` : ""}</span><div class="bar" aria-hidden="true">${st.map(s => `<i class="${s}"></i>`).join("")}</div></button>`;
  }).join("");
  $("#main").innerHTML = `<button class="wide" data-do="new">Новый ролик</button>${rows || `<p class="mute">Роликов пока нет. Начните с темы или со ссылки на YouTube.</p>`}`;
}
const cap = s => { s = String(s || ""); return s.charAt(0).toUpperCase() + s.slice(1); };

/* ---------- ход работы ---------- */
function vNow() {
  const a = P.autopilot || {}, S = P.status, run = STAGES.find(([k]) => S[k].state == "running");
  let cls = "", title, note = "", buttons;
  const start = t => `<button data-do="launch">${t}</button>`;
  if (busy()) {
    title = "Команда работает";
    note = a.state == "running" ? cap(a.msg) : run ? `${run[1]}: ${S[run[0]].msg || "идёт работа"}` : "";
    buttons = pushOn || pushHint() ? "" : `<button class="quiet" data-do="pushOn">Сообщить, когда понадоблюсь</button>`;
  } else if (a.state == "waiting") {
    cls = "you"; title = "Нужно ваше решение"; note = cap(a.msg.replace(/^ждёт вас: /, ""));
    const go = (t, s) => `<button data-do="tab" data-v="${t}">${s}</button>`;
    buttons = {script: go("script", "Читать сценарий"), facts: go("script", "Открыть факты"), images: go("frames", "Смотреть кадры"), frames: go("frames", "Смотреть кадры")}[a.need] || start(a.need == "money" ? "Разрешить траты" : "Продолжить работу");
    if (["facts", "frames"].includes(a.need)) buttons += `<button class="quiet" data-do="resume">Продолжить работу</button>`;
  } else if (a.state == "error" || STAGES.some(([k]) => S[k].state == "error")) {
    const bad = STAGES.find(([k]) => S[k].state == "error");
    cls = "bad"; title = "Работа остановилась"; note = bad ? `${bad[1]}: ${S[bad[0]].msg}` : cap(a.msg); buttons = start("Запустить снова");
  } else if (P.outputs.length) { title = "Ролик готов"; buttons = `<button data-do="tab" data-v="video">Смотреть видео</button><button class="quiet" data-do="launch">Доделать недостающее</button>`; }
  else { title = "Команда готова начать"; note = P.video ? "Образец: " + (P.video.title || P.video.url) : "Образец команда найдёт на YouTube сама."; buttons = start("Запустить команду"); }
  return `<section class="now ${cls}"><strong>${title}</strong>${note ? `<p>${esc(note)}</p>` : ""}<div class="mute">Потрачено ${usd(P.spent_usd)}</div>${buttons ? `<div class="row">${buttons}</div>` : ""}</section>
  <h2>Этапы</h2><ul class="steps">${STAGES.map(([k, t]) => `<li class="${S[k].state}"><span>${t}</span><span class="mute">${esc(S[k].msg || ({todo: "ещё не начат", done: "готово", running: "идёт работа", error: "ошибка", waiting: "ждёт"})[S[k].state])}</span></li>`).join("")}</ul>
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
function vScript() {
  const s = P.script;
  if (!s) return `<h2>Сценария ещё нет</h2><p class="mute">Он появится здесь, когда команда его напишет.</p>`;
  const rv = P.review, bad = P.fact_problems || [], ids = new Set(bad.map(b => b.id).filter(Boolean)), claims = ((P.facts || {}).claims || []).filter(c => ids.has(c.id));
  const unseen = [...new Set(bad.filter(b => b.why == "не проверена").map(b => b.n))], cites = [...new Set(bad.filter(b => b.cite).map(b => b.n))], fixes = Object.keys((P.facts || {}).fixes || {}).filter(n => claims.some(c => c.n == n));
  const dis = busy() ? "disabled" : "";
  let ch = "";
  return `<h2>${esc(s.title)}</h2>${s.title_ru ? `<p class="mute">${esc(s.title_ru)}</p>` : ""}
  <p class="mute">${plural(s.scenes.length, "сцена", "сцены", "сцен")}, около ${Math.max(1, Math.round((s.est_seconds || 0) / 60))} мин${rv ? `. Оценка редактора ${esc(rv.score)} из 10` : ""}</p>
  ${rv && rv.verdict ? `<p>${esc(rv.verdict)}</p>` : ""}
  ${bad.length && P.fact_gate ? `<h2>Факты требуют внимания</h2>
    ${unseen.length ? `<p>Не проверены сцены: ${unseen.join(", ")}.</p><button class="quiet" data-do="facts" ${dis}>Проверить историю</button>` : ""}
    ${cites.length ? `<p>Цитаты в сценах ${cites.join(", ")} сверяются на компьютере.</p>` : ""}
    ${fixes.length ? `<button class="wide" data-do="fix" ${dis}>Исправить по источникам</button>` : ""}
    ${claims.map(c => `<div class="fact"><p><span class="err">${VERDICT[c.verdict] || esc(c.verdict)}</span>, сцена ${c.n}: ${esc(c.claim)}</p><div class="mute">${esc(c.note)}</div><button class="text" data-do="source" data-v="${esc(c.id)}" ${dis}>У меня есть источник</button></div>`).join("")}` : ""}
  ${s.scenes.map(c => `${c.chapter && c.chapter != ch ? `<p class="chapter">${esc(ch = c.chapter)}</p>` : ""}<div class="scene"><b>${c.n}</b><p>${esc(c.narration)}</p>${c.cite ? "<span></span>" : `<button class="icon" data-do="edit" data-v="${c.n}" aria-label="Изменить сцену ${c.n}" ${dis}>${svg("M4 20l1-5L16 4l4 4L9 19z")}</button>`}</div>`).join("")}
  <div class="row">${approveBox("script", "Утвердить сценарий")}</div>`;
}

/* ---------- кадры ---------- */
function vFrames() {
  const all = allShots(), have = all.filter(h => hasImage(h.key)), bad = badFrames();
  if (!have.length) return `<h2>Кадров ещё нет</h2><p class="mute">Они появятся здесь по мере рисования.</p>`;
  const list = onlyBad && bad.length ? have.filter(h => bad.includes(h.key)) : have, stale = P.stale_shots || [], dis = busy() ? "disabled" : "";
  return `<p class="mute">Нарисовано ${have.length} из ${all.length}</p>
  ${bad.length ? `<div class="seg"><button data-do="filter" data-v="" aria-pressed="${!onlyBad}">Все</button><button data-do="filter" data-v="1" aria-pressed="${onlyBad}">С ошибками: ${bad.length}</button></div>` : ""}
  ${list.map(h => { const f = (P.frames || {})[h.key], flaw = bad.includes(h.key), name = `Сцена ${h.n}${h.i ? `, план ${h.i + 1}` : ""}`;
    return `<article class="shot ${flaw ? "flaw" : ""}"><button class="pic" data-do="view" data-v="${h.key}" aria-label="${name}: открыть кадр"><img loading="lazy" decoding="async" alt="" src="/api/projects/${P.id}/preview/${h.key}.png?v=${P.image_v[h.key + ".png"]}"></button>
    <p><b>${name}</b>${stale.includes(h.key) ? ` <span class="err">устарел: текст сцены изменился</span>` : ""}</p><p class="mute">${esc(h.beat || h.text)}</p>
    ${flaw ? `<p class="err">${esc((f.problems || []).map(q => q.what).join("; ") || "Контролёр нашёл ошибку")}</p>` : ""}
    <div class="row">${flaw ? `<button class="quiet" data-do="accept" data-v="${h.key}" ${dis}>Кадр годится</button>` : ""}<button class="quiet" data-do="redraw" data-v="${h.key}" ${dis}>Перерисовать</button></div></article>`; }).join("")}
  ${bad.length ? `<p class="mute">Чтобы утвердить кадры, сначала примите или перерисуйте кадры с ошибками.</p>` : approveBox("images", "Утвердить кадры")}`;
}

/* ---------- видео ---------- */
function vVideo() {
  const lang = f => f.replace(/^video_|\.mp4$/g, ""), sh = P.shorts || [];
  if (!P.outputs.length && !sh.length) return `<h2>Видео ещё не собрано</h2><p class="mute">Готовый ролик появится здесь после монтажа.</p>`;
  return P.outputs.map(o => { const l = lang(o), u = file("output", o) + "?t=" + Math.floor(P.updated);
    return `<h2>${esc(CFG.voices[l] || l)}</h2><video controls playsinline preload="metadata" src="${u}"></video><div class="row"><a class="btn quiet" href="${u}" download="${esc(P.name)} ${esc(l)}.mp4">Скачать видео</a>${P.seo_files.includes(`seo_${l}.txt`) ? `<button class="quiet" data-do="seo" data-v="${esc(l)}">Название и описание</button>` : ""}</div>`; }).join("")
  + (sh.length ? `<h2>Shorts</h2><div class="shorts">${sh.map(s => `<video controls playsinline preload="metadata" src="${file("output", s.file)}"></video>`).join("")}</div>` : "");
}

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
  <p class="mute">Языки</p>${Object.entries(CFG.voices).map(([k, v]) => `<label class="check"><input type="checkbox" name="langs" value="${k}" ${langs.includes(k) ? "checked" : ""}>${esc(v)}</label>`).join("")}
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
  const sc = P.script.scenes.find(c => c.n == n), was = sc.narration, id = P.id;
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
  v.innerHTML = `<div class="pan"><img alt="Кадр ${k}" src="${file("images", k + ".png")}?t=${P.image_v[k + ".png"]}"></div><div class="foot"><button class="wide quiet" data-do="close">Закрыть</button></div>`;
  v.querySelector(".pan").onclick = e => e.currentTarget.classList.toggle("zoom");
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

/* ---------- нажатия ---------- */
const DO = {
  home: () => { location.hash = ""; }, retry: show, open: v => { location.hash = v; }, tab: go, "new": () => newFilm(), launch,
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
  edit: editScene, view, filter: v => { onlyBad = !!v; draw(); },
  accept: k => post(`frames/${k}/accept`),
  redraw: k => ask("Перерисовать кадр?", CFG.image_usd ? `Это платно, около ${usd(CFG.image_usd)}. Прежний кадр будет заменён.` : "Прежний кадр будет заменён.", "Перерисовать", () => post(`shots/${k}/image`)),
  remove: () => ask("Удалить ролик?", `«${esc(P.name)}» удалится вместе с кадрами, озвучкой и видео. Вернуть его нельзя.`, "Удалить", async () => { await api("projects/" + P.id, "DELETE"); location.hash = ""; }),
  seo: async l => {
    const r = await fetch(file("output", `seo_${l}.txt`), {cache: "no-store"});
    if (!r.ok) throw new Error("Не удалось открыть текст");
    sheet(`<h2>Название и описание</h2><label>Текст для YouTube<textarea id="seo" readonly rows="12">${esc(await r.text())}</textarea></label>${foot("Скопировать")}`, async () => {
      const t = $("#seo");
      if (navigator.clipboard) await navigator.clipboard.writeText(t.value); else { t.select(); document.execCommand("copy"); }
      toast("Скопировано");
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
