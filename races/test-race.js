const assert=require('node:assert/strict')
const simulate=require('./web/sim'),direct=require('./web/director')
let count=0
for(const dur of [10,15,30])for(let course=0;course<3;course++)
for(let level=0;level<3;level++)for(let num=2;num<=4;num++)
for(const seed of [1,26,999999]){
 const sim=simulate(seed,num,dur,course,level)
 assert.equal(new Set(sim.rank).size,num)
 assert.ok(sim.times.every(Number.isFinite))
 assert.equal(sim.events.some(e=>e[2]==='jump'),course===2)
 const d=direct(sim,dur,2,level,'4589')
 for(let t=0;t<=dur;t+=.25){
  const f=d.frame(t)
  assert.ok(f.objects.length<=32&&f.objects.flat().every(Number.isFinite))
 }
 const last=d.frame(dur-2.25)
 assert.ok(Math.abs(last.objects[sim.rank[0]][1]-sim.finish)<12)
 count++
}
console.log(count,'races passed')
