"use strict";
/* Монтаж по репликам готового фильма. Работает без распознавания речи и внешних API. */
const Excerpts = (() => {
  const stamp = s => Math.floor(s/60)+":"+String(Math.floor(s%60)).padStart(2,"0");
  const length = (rows, {first,last}) => +(rows[last].end-rows[first].start).toFixed(3);
  const seconds = s => Number(s.toFixed(1)).toLocaleString("ru")+" с";
  const spanName = ({first,last}) => first===last ? "Сцена "+(first+1) : "Сцены "+(first+1)+"–"+(last+1);
  const same = (a,b) => a.first===b.first && a.last===b.last;
  const scissors = () => svg("M9 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0zm0 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0zM8.5 8l12 12M8.5 16l12-12");

  // Prefer strong openings and complete scenes near the requested length.
  // Rank locally, never call a provider or present the score as a view forecast.
  function suggest(rows, target, limit) {
    const ranked=[];
    for(let i=0;i<rows.length;i++){
      const text=rows[i].text.trim();
      const question=/[?？؟]/.test(text);
      const figure=/\d{2,}/.test(text);
      const twist=/^(?:but|yet|however|instead|но|однако|вдруг|вместо|алайда|бірақ|pero|sin embargo|mais|doch|ama)(?:[ ,.!]|$)/iu.test(text);
      const reason=question?"Вопрос":twist?"Поворот":figure?"Дата или число":!i?"Начало фильма":"Фрагмент";
      let choice=null;
      for(let j=i;j<rows.length;j++){
        const s=rows[j].end-rows[i].start;
        if(s>limit+1e-6 || (j>i && s>target*1.18)) break;
        const score=(question?2.4:twist?1.9:figure?1.4:!i?1:0) + (text.length ? 0 : -1)
          + (/[.!?。！？؟]$/.test(rows[j].text.trim()) ? .5 : 0) - Math.abs(s-target)/target*7.5;
        if(!choice || score>choice.score)choice={first:i,last:j,score,reason};
        if(s>=target)break;
      }
      if(choice)ranked.push(choice);
    }
    const picks=[];
    for(const c of ranked.sort((a,b)=>b.score-a.score || a.first-b.first)){
      if(picks.length && length(rows,c)<target*.42)continue;
      if(picks.every(x=>c.last<x.first||c.first>x.last))picks.push(c);
      if(picks.length===3)break;
    }
    return picks;
  }

  function launchButton(lang) {
    if(!P.timings?.[lang]?.length)return "";
    return `<button class="cutLaunch" data-do="excerpts" data-v="${esc(lang)}" ${busy()?"disabled":""}>
      ${scissors()}<span>Клипы из фильма<small>По тексту или из подборки · до 3 за раз</small></span>${icon("right")}</button>`;
  }

  function shelf() {
    const items=P.excerpts||[], job=P.excerpt_job||{};
    const running=P.running?.includes("excerpts");
    const note=running ? `<p class="cutStatus" role="status">Собираю клип ${job.state==="running"?job.index+" из "+job.total:""}… Страницу можно закрыть.</p>`
      : job.state==="error"?`<p class="err" role="alert">${esc(job.msg)}</p>`
      : job.state==="running"?'<p class="mute">Нарезка прервалась. Уже готовые клипы сохранены.</p>':"";
    if(!items.length)return note;
    return note+`<h2>Мои клипы · ${items.length}</h2><div class="cutShelf">${items.map(x=>{
      const label=spanName(x)+" · "+x.lang.toUpperCase()+" · "+x.ratio;
      const name=esc(P.name)+"-"+(x.first+1)+"-"+(x.last+1)+"-"+esc(x.lang)+"-"+x.id.slice(0,5);
      return `<article><video controls playsinline preload="metadata" aria-label="${esc(label)}" src="${file("output",x.file)}"></video>
       <div><small>${esc(label)} · ${seconds(x.seconds)}</small><b>${esc(x.title || spanName(x))}</b>
       <div class="cutLinks"><a class="btn quiet" download="${name}.mp4" href="${file("output",x.file)}">MP4</a>
       ${x.srt?`<a class="btn quiet" download="${name}.srt" href="${file("output",x.srt)}">SRT</a>`:""}
       <button class="icon" data-do="cutDelete" data-v="${esc(x.id)}" aria-label="Удалить клип, ${esc(label)}">${svg("M4 6h16m-11 0V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7")}</button></div></div></article>`;
    }).join("")}</div>`;
  }

  function remove(uid) {
    const pid=P.id;
    ask("Удалить клип?","Удалятся только выбранный MP4 и его субтитры. Полный фильм сохранится.","Удалить",async()=>{
      await api(`projects/${pid}/excerpts/${uid}`,"DELETE");
      await load();
    });
  }

  const formats={"9:16":"Вертикаль","1:1":"Квадрат","16:9":"Широкий"};
  const layouts={fit:"Весь кадр",crop:"Заполнить"};
  const captions={white:"Белые",gold:"Золото",off:"Без титров"};
  const segment=(key,labels)=>`<div class="seg">${Object.entries(labels).map(([k,label])=>
    `<button type="button" data-kind="${key}" data-key="${k}" aria-pressed="false">${label}</button>`).join("")}</div>`;
  function styles(){
    try{
      const items=JSON.parse(getPref("cutStyles","[]"));
      return items.filter(x=>x && typeof x.name==="string"&&Object.hasOwn(formats,x.ratio)&&
        Object.hasOwn(layouts,x.layout)&&Object.hasOwn(captions,x.captions)&&Number.isInteger(x.focus)&&x.focus>=0&&x.focus<=100).slice(0,6);
    }catch{return []}
  }

  async function open(lang) {
    const pid=P.id, page=seq, path=`projects/${pid}/excerpts/${encodeURIComponent(lang)}`;
    const film=await api(path);
    if(page!==seq || P?.id!==pid || tab!=="video")return;
    const rows=film.rows, canCaption=film.has_text&&!film.burned;
    const state={pane:"picks",target:30,edge:"first",ratio:"9:16",layout:"fit",focus:50,captions:canCaption?"white":"off"};
    let choices=suggest(rows,state.target,film.limit), pick=choices[0], presets=styles();
    if(!pick)return toast(`Нет целых сцен короче ${film.limit} секунд.`);
    document.querySelectorAll("#films video").forEach(v=>v.pause());
    const url=file("output","video_"+lang+".mp4")+ver("output/video_"+lang+".mp4");
    const data=()=>({ratio:state.ratio,layout:state.layout,focus:state.focus,captions:state.captions});
    const selected=()=>$("#cutBatch").checked?choices:[pick];
    sheet(`<h2>Клипы из фильма</h2>
      <section class="cutEditor">
        <div class="cutMonitor">
          <div id="cutFrame"><canvas width="128" height="72" aria-hidden="true"></canvas>
            <video playsinline preload="auto" src="${esc(url)}" aria-label="Предпросмотр фрагмента"></video><span id="cutCaption"></span></div>
          <span id="cutRatio"></span><small id="cutWhich"></small>
        </div>
        <div class="cutBar"><button class="icon" type="button" id="cutPlay" aria-label="Смотреть фрагмент">${icon("play")}</button>
          <input type="range" aria-label="Позиция в клипе" id="cutTime" min="0" step=".01" value="0"><output id="cutPosition"></output></div>
        <p id="cutWarning" class="mute" hidden>Нет предпросмотра в этом браузере. Таймкоды доступны.</p>
        ${segment("pane",{picks:"Подборка",text:"По тексту",look:"Оформление"})}
        <div data-pane="picks">
          <div class="cutLine"><b>Ориентир</b>${segment("target",{15:"15 с",30:"30 с",60:"60 с"})}</div>
          <div id="cutPicks"></div>
          <p class="mute">Подбираем целые сцены по длительности и первым фразам. Границы можно изменить во вкладке «По тексту».</p>
        </div>
        <div data-pane="text" hidden>
          <div class="cutEdges"><button type="button" data-kind="edge" data-key="first"></button>
            <button type="button" data-kind="edge" data-key="last"></button></div>
          <input type="search" id="cutQuery" enterkeyhint="search" placeholder="Слово или номер сцены" aria-label="Поиск по субтитрам">
          <div id="cutRows"></div>
        </div>
        <div data-pane="look" hidden>
          <div id="cutSaved"></div>
          <b>Формат кадра</b>
          ${segment("ratio",{"9:16":"9:16","1:1":"1:1","16:9":"16:9"})}
          <div id="cutLayouts">${segment("layout",layouts)}
            <label id="cutFocus">Какая часть кадра останется<input type="range" min="0" max="100" step="1" value="50" aria-label="Положение кадра"></label>
            <p class="mute" id="cutLayoutNote"></p></div>
          ${canCaption?`<b>Субтитры</b>${segment("captions",captions)}`:
            `<p class="mute">${film.burned?"В фильме уже есть титры. Второй слой отключён.":"Файл субтитров отсутствует. Выберите сцены по номеру."}</p>`}
          <div class="cutSave"><input id="cutName" placeholder="Мой стиль" maxlength="28" aria-label="Название стиля">
            <button type="button" class="quiet" id="cutSave">Сохранить</button></div>
          <p class="mute">До шести стилей в этом браузере. Сохраняются формат, кадрирование и вид титров.</p>
        </div>
        <label class="check" id="cutBatchLabel" hidden><input id="cutBatch" type="checkbox"><span></span></label>
        ${film.legacy?'<p class="mute">Ранний монтаж. Проверьте, есть ли уже титры в кадре.</p>':""}
        <p class="err" id="cutLimit" role="alert" hidden></p>
      </section>${foot("Создать клип")}`,async()=>{
        const spans=selected().map(({first,last})=>({first,last}));
        if(spans.some(x=>length(rows,x)>film.limit))return false;
        await api(path,"POST",{...data(),source:film.source,spans});
        if(page===seq){toast("Нарезка запущена. Готовые файлы появятся в разделе «Видео».");await load()}
      });

    const form=$("#sheet form"), frame=$("#cutFrame"), player=frame.querySelector("video"), track=$("#cutTime");
    const backdrop=frame.querySelector("canvas"), ctx=backdrop.getContext("2d");
    const cap=$("#cutCaption"), play=$("#cutPlay"), submit=form.querySelector("[type=submit]");
    const batch=$("#cutBatch"), search=$("#cutQuery"), list=$("#cutRows");
    const start=()=>rows[pick.first].start, end=()=>rows[pick.last].end;
    let tick=0, lastPaint=-1, lineCues=[];
    function paint(){
      const t=player.currentTime, pos=Math.min(length(rows,pick),Math.max(0,t-start()));
      if(!track.matches(":active"))track.value=pos;
      $("#cutPosition").textContent=stamp(pos)+" / "+stamp(length(rows,pick));
      const phrase=state.captions!=="off" && lineCues.find(([a,b])=>a<=t&&t<b);
      const text=phrase?phrase[2]:"";
      if(cap.textContent!==text)cap.textContent=text;
      if(ctx && !backdrop.hidden && player.readyState>=2 && Math.abs(lastPaint-t)>.065){
        ctx.drawImage(player,0,0,128,72);lastPaint=t;
      }
    }
    function watch(){
      if(!form.isConnected || !$("#sheet").open){player.pause();return}
      if(player.currentTime>=end()){player.pause();player.currentTime=Math.max(start(),end()-.04);paint();return}
      paint();
      if(!player.paused)tick=requestAnimationFrame(watch);
    }
    function seekStart(){
      player.pause();
      if(player.readyState>=1)player.currentTime=start();
      lineCues=rows.slice(pick.first,pick.last+1).flatMap(r=>r.cues);
      track.max=length(rows,pick);track.value=0;paint();
    }
    player.onloadedmetadata=seekStart;
    player.ontimeupdate=()=>{if(!player.paused && player.currentTime>=end())player.pause()};
    player.onloadeddata=player.onseeked=paint;
    player.onplay=()=>{
      play.innerHTML=svg("M8 5v14M16 5v14");play.setAttribute("aria-label","Пауза");
      cancelAnimationFrame(tick);watch();
    };
    player.onpause=()=>{
      cancelAnimationFrame(tick);play.innerHTML=icon("play");play.setAttribute("aria-label","Смотреть фрагмент");
    };
    player.onerror=()=>{$("#cutWarning").hidden=false;play.disabled=track.disabled=true};
    $("#sheet").addEventListener("close",()=>{
      cancelAnimationFrame(tick);player.pause();player.onerror=null;
      player.removeAttribute("src");player.load();
    },{once:true});
    play.onclick=frame.onclick=async()=>{
      if(!player.paused)return player.pause();
      if(player.currentTime<start() || player.currentTime>=end()-.045)player.currentTime=start();
      try{await player.play()}catch(e){if(e.name!=="AbortError")toast("Не удалось запустить просмотр.")}
    };
    track.oninput=()=>{player.currentTime=start()+Number(track.value);paint()};
    search.oninput=()=>filter();
    form.addEventListener("keydown",ev=>{
      if(ev.key==="Enter" && ev.target.tagName==="INPUT"){
        ev.preventDefault();ev.target.blur();
        if(ev.target.id==="cutName")$("#cutSave").click();
      }
    });
    const rowButtons=rows.map((r,i)=>`<button type="button" data-kind="row" data-key="${i}">
        <small>${i+1} · ${stamp(r.start)}</small><span>${esc(r.text||"Сцена "+(i+1))}</span></button>`);
    list.innerHTML=rowButtons.join("")+`<p class="mute" hidden>Совпадений нет. Попробуйте другое слово или номер.</p>`;
    const buttons=[...list.querySelectorAll("button")];
    function filter(){
      const q=search.value.trim().toLowerCase();
      let shown=0;
      buttons.forEach((b,i)=>{
        b.hidden=!!q && !rows[i].text.toLowerCase().includes(q) && String(i+1)!==q;
        if(!b.hidden)shown++;
      });
      list.querySelector("p").hidden=!!shown;
    }
    function update(){
      for(const block of form.querySelectorAll("[data-pane]"))block.hidden=block.dataset.pane!==state.pane;
      for(const b of form.querySelectorAll(".seg button,.cutEdges button"))
        b.setAttribute("aria-pressed",String(state[b.dataset.kind])===b.dataset.key);
      const total=length(rows,pick);
      $("#cutWhich").textContent=spanName(pick)+" · "+seconds(total);
      $("#cutRatio").textContent=state.ratio;
      frame.dataset.ratio=state.ratio;
      frame.style.aspectRatio=state.ratio.replace(":","/");
      const cover=state.layout==="crop"||state.ratio==="16:9";
      player.style.objectFit=cover?"cover":"contain";
      player.style.objectPosition=cover?state.focus+"% center":"center";
      backdrop.hidden=cover;
      cap.style.color=state.captions==="gold"?"#ffce5d":"white";
      $("#cutLayouts").hidden=state.ratio==="16:9";
      $("#cutFocus").hidden=state.layout!=="crop";
      $("#cutFocus input").value=state.focus;
      $("#cutLayoutNote").textContent=state.layout==="fit"?"Полный кадр на размытом фоне. Удобно для карт, схем и пейзажей.":
        film.burned?"Проверьте края кадра. Встроенные титры могут обрезаться.":"Передвиньте ползунок, чтобы оставить главное в кадре.";
      $("#cutPicks").innerHTML=choices.map((c,i)=>`<button type="button" data-kind="pick" data-key="${i}" aria-pressed="${same(pick,c)}">
        <span><small>${c.reason} · ${stamp(rows[c.first].start)} · ${spanName(c)}</small>
        <b>${esc(rows[c.first].text||spanName(c))}</b></span><strong>${seconds(length(rows,c))}</strong></button>`).join("");
      for(const [edge,title] of [["first","Начало"],["last","Конец"]]){
        const row=rows[pick[edge]];
        form.querySelector(`[data-kind="edge"][data-key="${edge}"]`).innerHTML=`<small>${title} · ${stamp(edge==="first"?row.start:row.end)}</small>Сцена ${pick[edge]+1}`;
      }
      buttons.forEach((b,i)=>b.setAttribute("aria-pressed",i>=pick.first && i<=pick.last));
      const canBatch=choices.length>1 && choices.some(x=>same(pick,x));
      if(!canBatch)batch.checked=false;
      $("#cutBatchLabel").hidden=!canBatch;
      $("#cutBatchLabel span").textContent=`Собрать всю подборку · ${choices.length} MP4`;
      const err=$("#cutLimit");
      err.hidden=total<=film.limit;
      err.textContent=err.hidden?"":`Сократите фрагмент до ${film.limit} с. Сейчас ${seconds(total)}.`;
      submit.disabled=!err.hidden;
      submit.textContent=batch.checked?"Создать "+choices.length+" клипа":"Создать клип · "+seconds(total);
      paint();
    }
    function showStyles(){
      $("#cutSaved").innerHTML=presets.length?`<div class="cutSave"><select aria-label="Выбрать стиль" id="cutStyle">
        <option value="">Мои стили</option>${presets.map((x,i)=>`<option value="${i}">${esc(x.name)} · ${x.ratio}</option>`).join("")}</select>
        <button type="button" class="icon" aria-label="Убрать выбранный стиль" id="cutForget" disabled>${icon("close")}</button></div>`:"";
      if(!presets.length)return;
      const select=$("#cutStyle");
      select.onchange=()=>{
        $("#cutForget").disabled=select.value==="";
        if(select.value==="")return;
        const {ratio,layout,focus,captions}=presets[+select.value];
        Object.assign(state,{ratio,layout,focus,captions:canCaption?captions:"off"});
        update();
      };
      $("#cutForget").onclick=()=>{
        if(select.value==="")return;
        persist(presets.filter((_,i)=>i!==+select.value),"Стиль удалён");
      };
    }
    function persist(next,msg){
      const text=JSON.stringify(next);
      pref("cutStyles",text);
      if(getPref("cutStyles")!==text)return toast("Нет доступа к памяти браузера.");
      presets=next;showStyles();toast(msg);
    }
    $("#cutSave").onclick=()=>{
      const input=$("#cutName"), name=input.value.trim();
      if(!name){input.focus();return toast("Дайте стилю название.")}
      if(presets.some(x=>x.name.toLowerCase()===name.toLowerCase()))return toast("Такое название уже есть.");
      if(presets.length>=6)return toast("Сначала удалите один из шести стилей.");
      persist([{...data(),name},...presets],"Стиль сохранён");input.value="";
    };
    batch.onchange=update;
    $("#cutFocus input").oninput=e=>{
      state.focus=Number(e.target.value);
      player.style.objectPosition=state.focus+"% center";
    };
    form.addEventListener("click",ev=>{
      const button=ev.target.closest("button[data-kind]");
      if(!button || form.getAttribute("aria-busy")==="true")return;
      const {kind,key}=button.dataset, n=Number(key);
      if(kind==="target"){
        state.target=n;choices=suggest(rows,n,film.limit);
        pick=choices[0];batch.checked=false;seekStart();
      }else if(kind==="pick"){
        pick=choices[n];seekStart();
      }else if(kind==="row"){
        batch.checked=false;
        if(state.edge==="first"){
          pick={first:n,last:Math.max(n,pick.last)};
          state.edge="last";
        }else{
          pick={first:Math.min(n,pick.first),last:n};
          state.edge="first";
        }
        seekStart();
      }else if(["pane","ratio","edge","layout","captions"].includes(kind)){
        state[kind]=key;
      }
      update();
      if(kind==="pane" && key==="text" && !search.value)list.scrollTop=buttons[pick.first].offsetTop;
      if(kind==="pick" && frame.getBoundingClientRect().top<$("#sheet").getBoundingClientRect().top)$("#sheet").scrollTop=0;
    });
    showStyles();seekStart();update();
  }
  return {launchButton,shelf,open,remove,suggest};
})();

