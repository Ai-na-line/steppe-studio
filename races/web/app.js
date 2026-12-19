const shader=`
#version 300 es
precision highp float;
#define V vec3
float sq(float a){return a*a;}
V ice=V(28.,194.,255.),pink=V(255.,42.,107.),white=V(255.,255.,255.),navy=V(6.,13.,40.);
V colors[4] = V[4](V(255.,29.,71.),V(0.,211.,255.),V(255.,172.,7.),V(61.,255.,108.));
uniform float bend,center,gaps,finish,theme,ang,yaw,cam,dist;
uniform int count,players;
uniform vec4 o[32];
out vec4 frag;
void main(){
if(theme>1.5){ice=V(20,255,182);navy=V(0,32,35);pink=V(245,211,50);}else if(theme>.5){ice=V(255,105,27);navy=V(42,7,36);pink=V(255,44,129);}
float i=gl_FragCoord.x,j=1280.-gl_FragCoord.y;
float ca=cos(ang),sa=sin(ang),u=cos(yaw),v=sin(yaw);
V R=V(u,-v,0.),U=V(v*ca,u*ca,sa),D=V(v*sa,u*sa,-ca),eye=V(center,cam,0.)-D*dist;
 V ray=D+R*((i-360.)/1010.)+U*((640.-j)/1010.);
 float t=-eye.z/ray.z;V p=eye+ray*t;
 float localX=p.x-bend*sin(p.y/370.0);float x=abs(localX),y=p.y,b=abs(x-290.),k=y+5000.;
 int m=int(k)%160;
 V c=(theme>1.5?V(2,68,71):theme>.5?V(84,19,64):V(17.,38.,82.))+ice*(.19/(1.+sq(b/50.)))+V(8.,14.,27.)*(1./(1.+sq((localX-90.)/70.)));
 if(int(k)%80<2||int(x+40.)%80<2)c=c+ice*.065;
 if(x>230.&&x<265.&&int(k+abs(x-247.)*.85)%160<12)c=ice*.6;
 if(y>=finish&&y<finish+58.||y>=-58.&&y<0.)c=(int((localX+290.)/29.)+int((y+58.)/29.))%2==1?white:navy;
 if(x>290.)c=navy+ice*(.25/(1.+sq((x-300.)/30.)))+pink*(.33/(1.+sq((x-355.)/12.)));
 if(x>331.&&x<346.&&m<130)c=V(36.,53.,97.);
 if(x>350.&&x<354.)c=pink;
 float side=localX<0.?-1.:1.;
 float tt=(38.-eye.z)/ray.z;V top=eye+ray*tt;top.x-=bend*sin(top.y/370.0);
 if(abs(top.x)>290.&&abs(top.x)<327.){
 t=tt;float a=abs(top.x)-290.;
 c=a<5.?white:a<10.?ice:a>33.?ice*.6:(int(top.y+5000.)%130<101?V(59.,86.,153.):navy);
 if(a>13.&&a<30.&&int(top.y+5000.)%260<117)c=pink;
 }else if(x>290.&&abs(top.x)<=290.){
 t=tt;float z=top.z;c=z>29.||z<5.?ice:V(10.,32.,84.);
 }
 if(gaps>0.5 && y>0.0 && y<finish && x<290.0){
 float ramp=y-1370.0-2450.0*floor((y-1370.0)/2450.0);
 if(ramp<100.0)c=(int(ramp+x*.42)%34<12?white:ice*.55);
 else if(ramp<405.0)c=(ramp<112.0||ramp>393.0)?pink:navy*.25;
 }

 for(int l=0;l<count;l++){
 vec4 a=o[l];float dx=p.x-a[0],dy=p.y-a[1],r=a[2];bool ball=l<players;
 if(abs(dx)>165.||abs(dy)>230.)continue;
 V col=ball?colors[l]:(a[3]>0.?pink:ice);
 float dd=sq(dx)+sq(dy),rr=r*r;
 if(x<290.){
 c=c+col*((ball?.6:.29)/(1.+dd/(rr*1.9)));
 if(ball&&dy<0.)c=c+col*(.52*max(0.,1.+dy/225.)/(1.+sq(dx/16.)));
 if(dd<rr*2.)c=c*(.36+.32*dd/rr);
 float f=(eye.z+30.)/(-ray.z);
 if(sq(eye.x+ray.x*f-a[0])+sq(eye.y+ray.y*f-a[1])<rr)c=c+col*.32;
 }
 }
 for(int l=0;l<count;l++){
 vec4 a=o[l];float r=a[2];if(abs(p.x-a[0])>200.||abs(p.y-a[1])>430.)continue;
 V q=eye-V(a[0],a[1],30.+(l<players?a[3]:0.));
 if(l<players){
 float B=dot(q,ray),A=dot(ray,ray),H=B*B-A*(dot(q,q)-r*r);if(H<=0.)continue;
 float f=(-B-sqrt(H))/A;if(f>=t)continue;t=f;
 V n=(q+ray*t)*(1./r);float h=dot(n,U),w=dot(n,R),z=-dot(n,D);
 V col=colors[l];float light=max(0.,.65*h-.48*w+.55*z);
 c=col*(.38+.75*light)+white*(.32*sq(light*light)+.62*sq(1.-z));
 if(sq(w/.87)+sq((h+.075)/.59)<1.){
 c=navy+ice*(.15*max(0.,h+.3));
 float e=sq((abs(w)-.31)/.106)+sq((h+.06)/.275);
 c=c+col*(.8/(1.+e));if(e<1.)c=white;
 }
 if(sq((w+.34)/.39)+sq((h-.63)/.09)<1.||abs(w)>.87&&h>-.26)c=c+white*.7;
 }else{
 V col=a[3]>0.?pink:ice;
 float f=(62.-eye.z)/ray.z;
 float rad=sqrt(sq(q.x+ray.x*f)+sq(q.y+ray.y*f))/r;
 if(rad<1.&&f<t){
 t=f;c=rad>.94?white:rad>.82?col:rad>.74?navy:V(36.,68.,127.)+col*.22;
 float a1=abs(q.x+ray.x*f)/r,b1=(q.y+ray.y*f)/r;
 if(abs(b1+a1-.23)<.10&&a1<.41||abs(b1+a1+.09)<.09&&a1<.41)c=white;
 }else{
 float B=q.x*ray.x+q.y*ray.y,A=sq(ray.x)+sq(ray.y),H=B*B-A*(sq(q.x)+sq(q.y)-r*r);if(H<=0.)continue;
 f=(-B-sqrt(H))/A;float z=eye.z+f*ray.z;if(z<0.||z>62.||f>=t)continue;t=f;
 float s=(q.x+f*ray.x)/r;
 c=(z<8.||abs(z-33.)<4.||z>54.?col:V(17.,40.,91.))*(.55+.52*abs(s))+white*(.38/(1.+sq((s+.58)*10.)));
 }}
 }
 float fog=clamp((y-cam-480.)/1500.,0.,.78);c=c*(1.-fog)+V(24.,57.,110.)*fog;
frag=vec4(c/255.,1.); }`;
const $=id=>document.getElementById(id),film=$('film'),ctx=film.getContext('2d'),stage=document.createElement('canvas'),msg=$('status'),seek=$('seek'),save=$('save'),btn=$('exportBtn'),pal=['#ff3459','#27dcff','#ffbd26','#4cff94'];
let director,gl,pr,theme=0,num=4,dur=15,hist,pins,t=0,playing=false,busy=false,start,ac,dest,master,muted=false,rec,events,ix,beat,link;
stage.width=720;stage.height=1280;
function init(){
gl=stage.getContext('webgl2',{alpha:false});if(!gl)throw Error('WebGL 2');
pr=gl.createProgram();
for(let [type,src] of [[gl.VERTEX_SHADER,'#version 300 es\nvoid main(){gl_Position=vec4(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.,0,1);}'],[gl.FRAGMENT_SHADER,shader.trim()]]){
let sh=gl.createShader(type);gl.shaderSource(sh,src);gl.compileShader(sh);if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(sh));gl.attachShader(pr,sh)}
gl.linkProgram(pr);if(!gl.getProgramParameter(pr,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(pr));gl.useProgram(pr)}
try{init()}catch(e){console.error(e);gl=null;$('info').textContent='2D · 720 × 1280'}
const intro=()=>$('intro').checked?2:0,span=()=>dur-intro()-2.25,clock=n=>'00:'+String(Math.floor(n)).padStart(2,'0')
const opts=()=>({course:$('course').selectedIndex,level:$('level').selectedIndex,camera:$('camera').selectedIndex,roster:Array.from($('drivers').children,e=>e.value).join('')})
function sim(){
 const {course,level,camera,roster}=opts()
 const race=simulate(+$('seed').value,num,dur,course,level)
 director=direct(race,dur,intro(),camera,roster)
 events=director.events
 $('trackInfo').textContent=race.pins.length+' препятствий · '+(course===2?Math.floor((race.finish-1370)/2450)+1:0)+' прыжков'
 Array.from($('drivers').children).forEach((e,i)=>e.hidden=i>=num)
}
function draw(){
const {objects,hud,...view}=director.frame(t),{cam,finish,bend,center}=view
if(gl){
let loc=k=>gl.getUniformLocation(pr,k);
for(let [k,v] of Object.entries({...view,theme}))gl.uniform1f(loc(k),v);
gl.uniform1i(loc('count'),objects.length);gl.uniform1i(loc('players'),num);gl.uniform4fv(loc('o[0]'),objects.flat());gl.viewport(0,0,720,1280);gl.drawArrays(gl.TRIANGLES,0,3);ctx.drawImage(stage,0,0)
}else{
const neon=['#38e1ff','#ff8138','#23fbc4'][theme],base=['#152f60','#532449','#064657'][theme],dark='#060d23';
function project(x,y,height=0){
 const {yaw,ang,dist}=view
 const dx=x-center,dy=y-cam,along=dx*Math.sin(yaw)+dy*Math.cos(yaw)
 const z=1010/Math.max(100,dist+along*Math.sin(ang)-height*Math.cos(ang))
 return [360+z*(dx*Math.cos(yaw)-dy*Math.sin(yaw)),640-z*(along*Math.cos(ang)+height*Math.sin(ang)),z]
}
function quad(x,y,w,l,c){ctx.fillStyle=c;ctx.beginPath();for(let [a,b] of [[0,0],[w,0],[w,l],[0,l]])ctx.lineTo(...project(x+a+bend*Math.sin((y+b)/370),y+b).slice(0,2));ctx.fill()}
function circle(x,y,r,c,h=r){ctx.fillStyle=c;ctx.beginPath();ctx.ellipse(x,y,r,h,0,0,7);ctx.fill()}
ctx.fillStyle=dark;ctx.fillRect(0,0,720,1280);
for(let j=Math.floor(cam/100)-10;j<cam/100+23;j++){
quad(-290,j*100,580,101,base);
for(let x=-240;x<=240;x+=80)quad(x,j*100,2,100,'#ffffff10');
quad(-290,j*100,580,2,'#ffffff10');
for(let k of [-1,1]){
quad(k*290,j*100,k*30,99,'#344e84');quad(k*290,j*100,k*6,100,neon);quad(k*303,j*100,k*12,80,j%4?neon:'#ff4678');
if(!(j%3))for(let q of [0,19]){let [x,y,z]=project(k*250+bend*Math.sin((j*100+q)/370),j*100+q);ctx.strokeStyle=neon;ctx.lineWidth=4*z;ctx.beginPath();ctx.moveTo(x-11*z,y);ctx.lineTo(x,y-10*z);ctx.lineTo(x+11*z,y);ctx.stroke()}}}
for(let y of [0,finish])if(Math.abs(y-cam)<1500)for(let i=0;i<20;i++)for(let j=0;j<2;j++)quad(i*29-290,y+j*29,30,30,(i+j)%2?'white':dark);
if(view.gaps)for(let y=1370;y<finish;y+=2450){quad(-290,y,580,100,neon);quad(-290,y+100,580,305,dark)}
objects.forEach(([x,y,r,m],i)=>{if(i>=num&&(y-cam< -810||y-cam>1500))return;let [u,v,z]=project(x,y,i<num?30+m:0);r*=z;let c=i<num?pal[i]:m?'#ff4585':neon;ctx.shadowBlur=32;ctx.shadowColor=c;circle(u,v,r,c,r*.74);ctx.shadowBlur=0;
if(i<num){let trail=ctx.createLinearGradient(u,v,u,v+4*r);trail.addColorStop(0,c+'af');trail.addColorStop(1,c+'00');ctx.fillStyle=trail;ctx.fillRect(u-r*.54,v,r*1.08,4*r);
let g=ctx.createRadialGradient(u-r*.36,v-r*.6,1,u,v,r);g.addColorStop(0,'white');g.addColorStop(.4,c);g.addColorStop(.92,c);g.addColorStop(1,dark);circle(u,v,r,g);circle(u,v+r*.11,r*.86,dark,r*.57);for(let k of [-1,1]){ctx.shadowBlur=10;ctx.shadowColor=c;circle(u+r*.31*k,v+r*.09,r*.12,'white',r*.28);ctx.shadowBlur=0}}
else{for(let j=1;j<22;j+=2)circle(u,v-j*z,r,j===11||j>18?c:dark,r*.75);circle(u,v-22*z,r*.87,base,r*.66);circle(u,v-23*z,r*.53,c,r*.38);circle(u,v-23*z,r*.38,dark,r*.26)}})}
for(const [type,x,y,size,value,color] of hud){
 if(type==='b'){
  ctx.fillStyle=color;ctx.beginPath();ctx.roundRect(x,y,size,value,size===value?size/2:Math.min(22,value/2));ctx.fill()
 }else{
  ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillStyle=color||'white'
  ctx.font='bold '+size+'px Arial, "Noto Color Emoji", sans-serif';ctx.fillText(value,x,y)
 }
}
seek.value=t;$('now').textContent=clock(t)}
function audio(){if(!ac){ac=new AudioContext();dest=ac.createMediaStreamDestination();master=ac.createGain();master.connect(ac.destination)}ac.resume();master.gain.value=muted?0:1}
function tone(f,g,len,bend=0){
let o=ac.createOscillator(),v=ac.createGain(),s=ac.currentTime;o.frequency.value=f;if(bend)o.frequency.exponentialRampToValueAtTime(bend,s+len*.6);v.gain.setValueAtTime(g,s);v.gain.exponentialRampToValueAtTime(.0001,s+len);o.connect(v);v.connect(master);if(busy)v.connect(dest);o.start();o.stop(s+len)}
function sound(){
let k=Math.floor(t*8),m=$('music').selectedIndex;
if(k>beat){beat=k;if(m<2){let f=[55,43.65,65.41,49][Math.floor(k/16)%4]*(m?.8:1);if(k%4===0)tone(165,.44,.34,44);if(k%2)tone(f*2,.2,.33);if(k%3===0)tone(f*[8,12,16,12][k%4],.1,.46);if(k%8===4)tone(390,.16,.11,100)}
}
while(ix<events.length&&events[ix][0]<=t){
 const [,i,kind]=events[ix++]
 if(kind==='hit'){tone(180,.18,.17,40);noise(.08,.1)}
 if(kind==='jump'){tone(180,.11,.45,920);tone(1240,.06,.48,510);noise(.32,.04)}
 if(kind==='cheer'){tone(660,.18,.6,1320);noise(1.65,.14,true)}
}}
function noise(len,gain,clap=false){
 const buffer=ac.createBuffer(1,Math.ceil(ac.sampleRate*len),ac.sampleRate),a=buffer.getChannelData(0)
 for(let j=0;j<a.length;j++)a[j]=(Math.random()*2-1)*gain*(1-j/a.length)*(clap?(.25+.75*Math.exp(-(j%2371)/520)):1)
 const s=ac.createBufferSource();s.buffer=buffer;s.connect(master);if(busy)s.connect(dest);s.start()
}
function pause(){playing=false;$('play').textContent='▶';cancelAnimationFrame(window.raf)}
function tick(){t=Math.min(dur,(performance.now()-start)/1000);draw();sound();if(busy)msg.textContent='Запись '+Math.floor(t/dur*100)+'% · Оставьте вкладку открытой';if(t>=dur){pause();if(busy)rec.stop()}else window.raf=requestAnimationFrame(tick)}
function run(){audio();if(t>=dur)t=0;beat=-1;ix=0;while(ix<events.length&&events[ix][0]<t)ix++;playing=true;$('play').textContent='Ⅱ';start=performance.now()-t*1000;tick()}
$('play').onclick=film.onclick=()=>{if(!busy)playing?pause():run()};
$('mute').onclick=()=>{muted=!muted;$('mute').style.opacity=muted?.36:1;if(master)master.gain.value=muted?0:1};
seek.oninput=()=>{pause();t=+seek.value;draw()};
function reset(){pause();sim();seek.max=dur;$('total').textContent=clock(dur);t=intro()+span()*.3;draw();save.style.display='none';msg.textContent=''}
for(let id of ['players','duration','theme'])Array.from($(id).children).forEach((b,i)=>b.onclick=()=>{$(id).querySelector('.on').classList.remove('on');b.classList.add('on');if(id==='players')num=i+2;else if(id==='duration')dur=[10,15,30][i];else theme=i;reset()});
$('intro').onchange=$('music').onchange=reset;$('seed').onchange=()=>{$('seed').value=Math.min(999999,Math.max(1,Math.round(+$('seed').value)));reset()};
$('shuffle').onclick=()=>{$('seed').value=1+Math.floor(Math.random()*999999);reset();t=0;run()};
let mime=window.MediaRecorder&&['video/mp4;codecs=avc1.42E01F,mp4a.40.2','video/mp4','video/webm;codecs=vp8,opus','video/webm'].find(v=>MediaRecorder.isTypeSupported(v)),ext=mime?.includes('mp4')?'mp4':'webm';
$('fmt').textContent=mime?ext.toUpperCase()+'  ·  720p':'';
function lock(b){busy=b;document.querySelectorAll('input,button,select').forEach(e=>e.disabled=b);btn.textContent=b?'Идёт запись…':'↓ На устройстве'}
btn.onclick=()=>{pause();if(!mime||!film.captureStream){msg.textContent='Для записи откройте студию в Chrome или Safari с поддержкой MediaRecorder';return}
try{audio();t=0;draw();let stream=film.captureStream(30),parts=[];stream.addTrack(dest.stream.getAudioTracks()[0]);rec=new MediaRecorder(stream,{mimeType:mime,videoBitsPerSecond:5200000});rec.ondataavailable=e=>{if(e.data.size)parts.push(e.data)};
rec.onstop=()=>{lock(false);stream.getVideoTracks()[0].stop();if(!parts.length){msg.textContent='Не удалось записать видео';return}if(link)URL.revokeObjectURL(link);link=URL.createObjectURL(new Blob(parts,{type:mime.split(';')[0]}));save.href=link;save.download='Stepp-'+$('seed').value+'.'+ext;save.style.display='block';save.textContent='Скачать '+save.download;msg.textContent='Видео готово';save.click()};
save.style.display='none';rec.start();lock(true);run()}catch(e){lock(false);msg.textContent='Ошибка записи: '+e.message}};
for(let i=0;i<4;i++){
 const sel=document.createElement('select')
 sel.setAttribute('aria-label','Участник '+(i+1))
 drivers.forEach(([icon,name],j)=>sel.add(new Option((icon||'●')+' '+name+(j>=12&&j<16?' '+(j-11):''),j.toString(36))))
 sel.selectedIndex=i;sel.onchange=()=>{$('preset').selectedIndex=5;reset()};sel.style.borderColor=pal[i];$('drivers').append(sel)
}
$('preset').onchange=()=>{Array.from($('drivers').children).forEach((e,i)=>e.selectedIndex=4*$('preset').selectedIndex+i);reset()}
for(const key of ['course','level','camera'])$(key).onchange=reset
reset()
const headers={'Content-Type':'application/json','X-Stepp':'race'}
async function refresh(){
 try{
 let res=await fetch('/api/races',{cache:'no-store'});if(!res.ok)throw Error();
 let rows=await res.json(),list=$('jobs');list.replaceChildren()
 for(let r of rows){
 let div=document.createElement('div');div.className='split';div.style.cssText='font-size:12px;margin-bottom:8px'
 div.textContent='#'+r.seed+' · '+r.duration+' с · '
 if(r.state==='ready'){let link=document.createElement('a');link.href='/api/races/'+r.id;link.textContent='Скачать MP4';div.append(link)}
 else div.append(document.createTextNode(r.state==='rendering'?r.progress+'%':r.state==='queued'?'В очереди':'Ошибка'))
 if(r.state!=='rendering'){
 let del=document.createElement('button');del.style.cssText='height:26px;padding:5px';del.textContent='×';del.title='Удалить';
 del.onclick=async()=>{if(confirm('Удалить заезд №'+r.seed+' с сервера?')){await fetch('/api/races/'+r.id,{method:'DELETE',headers});refresh()}};div.append(del)}
 list.append(div)}
 }catch{$('feedback').textContent='Нет связи с сервером'}
}
$('batch').onclick=async()=>{
 const count=+$('amount').value;if(!Number.isInteger(count)||count<1||count>100){$('feedback').textContent='Укажите от 1 до 100';return}
 $('batch').disabled=true
 try{let r=await fetch('/api/races',{method:'POST',headers,body:JSON.stringify({...opts(),seed:+$('seed').value,players:num,theme,duration:dur,intro:+$('intro').checked,music:$('music').selectedIndex,count})})
 $('feedback').textContent=r.ok?'Добавлено: '+count+'. Вкладку можно закрыть.':(await r.json()).detail;await refresh()
 }catch{$('feedback').textContent='Проверьте очередь и подключение'}finally{$('batch').disabled=false}
}
refresh();setInterval(refresh,4000)
