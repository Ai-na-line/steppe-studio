// Shared shot timing, camera and overlays. All coordinates use a 720 × 1280 frame.
const drivers=[
 ['','Рубин'],['','Лёд'],['','Золото'],['','Лайм'],
 ['🇰🇿','Казахстан'],['🇧🇷','Бразилия'],['🇦🇷','Аргентина'],['🇵🇹','Португалия'],
 ['🦁','Лев'],['🐯','Тигр'],['🐼','Панда'],['🦊','Лиса'],
 ['⚽','Футбол'],['⚽','Футбол'],['⚽','Футбол'],['⚽','Футбол'],
 ['😂','Смех'],['😎','Стиль'],['🤩','Звезда'],['😈','Чёртик']]
function direct(sim,dur,intro,camera,roster){
 const {hist,finish,pins,rank,times,course}=sim
 const colors=['#ff3459','#27dcff','#ffbd26','#4cff94'],dark='#070e25',white='#ffffff'
 const end=dur-2.25,span=end-intro,first=times[rank[0]],slow=1.15
 const speed=first/(span-slow*.68)
 const at=s=>s<first-speed*slow*.32?intro+s/speed:end+(s-first)/(.32*speed)
 const events=sim.events.filter(e=>e[0]<first).map(([s,i,k])=>[at(s),i,k])
 events.push([end,rank[0],'cheer'])
 const cast=rank.map((_,i)=>drivers[parseInt(roster[i],36)])
 const bend=course?106:0,curve=y=>bend*Math.sin(y/370)
 function frame(t){
  const sec=Math.max(0,Math.min(first,t<end-slow?(t-intro)*speed:first+(t-end)*.32*speed))
  const n=Math.min(hist.length-1,Math.floor(sec*60)),f=sec*60-n
  const h=hist[n].map((p,i)=>p.map((x,j)=>x+f*((hist[n+1]||hist[n])[i][j]-x)))
  const ys=h.map(p=>p[1]),lead=Math.max(...ys),avg=ys.reduce((a,b)=>a+b)/ys.length
  const cam=Math.min(finish-230,.65*lead+.35*avg+85+150*Math.max(0,1-sec))
  const recent=events.filter(([s,i,k])=>k==='hit'&&s<=t&&t-s<.43)
  const pulse=Math.max(0,...recent.map(([s])=>Math.sin((t-s)*7.3)))
  const close=Math.min(1,Math.max(0,(t-end+slow)/slow))
  const ang=camera===1?.3:camera===2?.86:.65+.21*Math.tanh(4*Math.sin(t*1.18))-.28*close
  const yaw=camera===1?0:.16*Math.sin(sec*1.5)-.12*Math.cos(cam/370)*(course?1:0)
  const dist=(camera===1?1170:1140-115*pulse-125*close)+Math.min(290,(lead-avg)*.55)
  const center=curve(cam)
  const objects=h.map(([x,y,z])=>[x+curve(y),y,30,z])
  for(const [x,b,r,m,a,o] of pins)if(Math.abs(b-cam)<1700){
   const y=b+o*Math.cos(sec*4+a)
   objects.push([x+m*Math.sin(sec*4+a)+curve(y),y,r,m])
  }
  const hud=[],box=(x,y,w,b,c)=>hud.push(['b',x,y,w,b,c])
  const txt=(x,y,k,s,c=white)=>hud.push(['t',x,y,k,s,c])
  function icon(x,y,r,i,face=''){
   const symbol=face||cast[i][0]
   box(x-r,y-r,r*2,r*2,colors[i])
   if(symbol)hud.push(['e',x,y,r*1.6,symbol])
   else txt(x,y,r,i+1+'',dark)
  }
  h.forEach(([x,y,z],i)=>{
   const dx=x+curve(y)-center,dy=y-cam
   const along=dx*Math.sin(yaw)+dy*Math.cos(yaw)
   const k=1010/(dist+along*Math.sin(ang)-(30+z)*Math.cos(ang))
   const u=360+k*(dx*Math.cos(yaw)-dy*Math.sin(yaw)),v=640-k*(along*Math.cos(ang)+(30+z)*Math.sin(ang))
   const afraid=recent.some(e=>e[1]===i)
   if(afraid||cast[i][0])icon(u,v,27*k,i,afraid?'😱':'')
  })
  box(52,62,616,99,dark)
  txt(177,98,25,'NEON  /  RUSH')
  txt(540,98,23,t>=end?'100 %':close?'SLOW MOTION':Math.min(99,Math.floor(lead/finish*100))+' %','#79f8fe')
  box(85,130,550,7,'#384364')
  ys.forEach((y,i)=>box(75+550*Math.min(1,y/finish),124,19,19,colors[i]))
  if(t<intro){
   box(70,228,580,202,dark);txt(360,281,43,'КТО ПЕРВЫЙ?')
   h.forEach((_,i)=>icon(360+126*(i-(h.length-1)/2),365,42,i))
   txt(360,550,92,String(Math.ceil((intro-t)*1.5)))
  }
  if(t>=end&&t<end+.55){box(198,873,324,68,dark);txt(360,906,32,'ФОТОФИНИШ')}
  if(t>=end+.55){
   const w=rank[0]
   box(43,686,634,445,dark)
   for(let j=0;j<74;j++)box((j*317+32*Math.sin(t*5+j)+720)%720,((t-end)*(300+j%12*31)+j*67)%1260,7,14,colors[j%4])
   txt(360,746,37,'№ '+(w+1)+'  ·  '+cast[w][1].toUpperCase(),colors[w])
   rank.slice(0,3).forEach((i,j)=>{
    const x=[360,163,557][j],y=928+j*46
    box(x-84,y,168,1099-y,colors[i]);txt(x,y+35,43,String(j+1),dark)
    icon(x,y-64,53,i)
    if(!j)hud.push(['e',x+46,y-98,56,'🥳'])
   })
  }
  return {objects,hud,cam,ang,yaw,dist,bend,center,gaps:+(course===2),finish}
 }
 return {frame,events}
}
if(typeof module!=='undefined'){
 module.exports=direct
 if(require.main===module){
  const [seed,num,dur,intro,course,level,camera,roster]=process.argv.slice(2)
  const sim=require('./sim.js')(+seed,+num,+dur,+course,+level)
  const d=direct(sim,+dur,+intro,+camera,roster)
  console.log(JSON.stringify({events:d.events,frames:Array.from({length:dur*30},(_,i)=>d.frame(i/30))}))
 }
}
