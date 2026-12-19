function simulate(seed,num,duration=15,course=2,level=1){let pins,events,hist;
let s=seed||1,rand=()=>((s=Math.imul(1664525,s)+1013904223>>>0)/4294967296);
pins=[];events=[];hist=[];
const rows={10:6,15:10,30:24}[duration], finish=610+rows*490;
for(let j=0;j<rows;j++){
 const y=550+j*490, phase=rand()*2*Math.PI;
 if(course===2 && j%5===2)continue
 switch((j+Math.floor(rand()*4))%5){
 case 0: // counterweighted rotor
   for(let f of [phase,phase+Math.PI])pins.push([0,y,42,136,f,136]);
   break;
 case 1: // opening gate
   pins.push([-128,y,48,63,phase,0],[128,y,48,63,phase+Math.PI,0]);
   break;
 case 2:
   pins.push([0,y,60,195,phase,0]);
   break;
 case 3:
   for(let x of [-175,0,175])pins.push([x,y,35,35,phase,0]);
   break;
 default:
   pins.push([-100,y-72,51,0,0,0],[100,y+72,51,0,0,0]);
 }
}
for(const p of pins)p[2]*=[.76,1,1.13][level]
const lift=y=>{
 if(course!==2||y<0||y>finish)return 0
 const d=(y+2450-1370)%2450
 return d<100?d*.42:d<420?42*(420-d)/320+95*4*(d-100)*(420-d)/102400:0
}
const jumped=Array(num).fill(-1)
const times=Array(num).fill(null),last=Array(num).fill(-1)
function impact(t,i){
 if(t-last[i]>.14){events.push([t,i,'hit']);last[i]=t}
}
let P=Array.from({length:num},(_,i)=>[(i-(num-1)/2)*135,0,rand()*170-85,400]);
for(let n=0;n<180*90;n++){
let time=n/180,lead=Math.max(...P.map(a=>a[1]));
if(n%3===0){
 hist.push(P.map(([x,y])=>[x,y,lift(y)]))
 if(times.every(v=>v!==null))break
}
P.forEach((q,i)=>{
let [x,y,u,v]=q;
if(times[i]!==null){q[1]+=3;return}
if(course)u-=145*Math.sin(y/370)/180;
u+=(-u*.85+200*Math.sin(time*4+i*5))/180;v+=((505-v)*3+Math.max(0,lead-y-90)*3)/180;x+=u/180;y+=v/180;
if(Math.abs(x)>260){if(Math.abs(u)>100)impact(time,i);x=Math.sign(x)*260;u*=-.85}
for(let [a,b,r,m,f,orbit] of pins){
if(Math.abs(y-b)>r+30+orbit)continue;
let dx=x-a-m*Math.sin(time*4+f),dy=y-b-orbit*Math.cos(time*4+f),L=Math.hypot(dx,dy)||.001;
if(L<r+30){dx/=L;dy/=L;x+=dx*(r+30-L);y+=dy*(r+30-L);let k=Math.min(0,(u-4*m*Math.cos(time*4+f))*dx+(v+4*orbit*Math.sin(time*4+f))*dy)*1.55;u-=k*dx;v-=k*dy;if(k< -150)impact(time,i)}}
Object.assign(q,[x,y,u,v]);
for(let z of P.slice(0,i)){if(Math.abs(lift(y)-lift(z[1]))>55)continue;let dx=x-z[0],dy=y-z[1],L=Math.hypot(dx,dy)||.001;if(L<60){dx/=L;dy/=L;let k=Math.min(0,(u-z[2])*dx+(v-z[3])*dy)*.93;if(k< -65){impact(time,i);impact(time,P.indexOf(z))}[dx,dy].forEach((d,j)=>{q[j]+=d*(60-L)/2;z[j]-=d*(60-L)/2;q[j+2]-=k*d;z[j+2]+=k*d})}}
})
P.forEach((q,i)=>{
 if(times[i]!==null)return
 q[0]=Math.max(-260,Math.min(260,q[0]))
 const y=q[1],old=hist.at(-1)[i][1]
 if(course===2&&lift(y)>0&&lift(old)===0&&q[3]>0&&time-jumped[i]>.5){
   jumped[i]=time
   q[3]=Math.max(710,q[3])
   events.push([time,i,'jump'])
 }
 if(y>=finish)times[i]=time+1/180
})
}
if(times.includes(null))throw Error('Race timeout')
const rank=times.map((_,i)=>i).sort((a,b)=>times[a]-times[b])
return {finish,pins,hist,events,rank,times,course}}
if(typeof module!=="undefined")module.exports=simulate;