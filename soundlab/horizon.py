import numpy as np, ctypes as c, random, subprocess, os
from scipy.signal import fftconvolve, butter,sosfilt
from ctypes.util import find_library
R=44100
lib=c.CDLL(find_library('fluidsynth') or 'libfluidsynth.so.3')
P=c.c_void_p; I=c.c_int
def fn(name,*args,res=I):
 f=getattr(lib,name);f.argtypes=args;f.restype=res;return f
settings=fn('new_fluid_settings',res=P)()
fn('fluid_settings_setnum',P,c.c_char_p,c.c_double)(settings,b'synth.sample-rate',R)
for x in (b'reverb',b'chorus'):fn('fluid_settings_setint',P,c.c_char_p,I)(settings,b'synth.'+x+b'.active',0)
s=fn('new_fluid_synth',P,res=P)(settings)
assert fn('fluid_synth_sfload',P,c.c_char_p,I)(s,os.getenv('SF2','/usr/share/sounds/sf2/TimGM6mb.sf2').encode(),1)>=0
def synth(n,*types):return fn('fluid_synth_'+n,P,*types)
write=synth('write_float',I,P,I,I,P,I,I)
on=synth('noteon',I,I,I);off=synth('noteoff',I,I);cc=synth('cc',I,I,I)
for ch,(program,pan) in enumerate([(0,62),(0,68),(42,80),(49,46),(48,77),(40,38),(43,64),(60,57),(47,64)]):
 synth('program_change',I,I)(s,ch,program);cc(s,ch,10,pan)
rng=random.Random(653);events=[]
bars=[62,66,67,62,66,68,67,60,69,70,72,69,71,73,70,62,71,74,75,73,76,78,74,63,64,67,71,73,76,79,81,75,82,83,84,82,84,85,84,80,78,74,69,57,61,58,52,46]
grid=np.r_[0,np.cumsum(240/np.array(bars))]
def at(m,x):return .35+grid[m]+x*60/bars[m]
def note(ch,x,n,v,l):
 t=at(m,x)+rng.uniform(-.013,.013)
 events.extend([(t,1,ch,n,int(v+rng.uniform(-3,3))),(t+l*60/bars[m],0,ch,n,0)])
chords={'d':[38,45,50,53,57,64],'b':[34,41,46,50,53,57],'f':[29,36,41,45,48,55],'c':[36,43,48,52,55,62],'g':[31,38,43,46,50,57],'a':[33,40,45,49,52,58],'e':[40,43,48,52,55,60],'h':[33,41,45,48,53,60]}
seq='dbfcdg ba'.replace(' ','')+'dbhegbca'+'bfdcgbda'+'gbhed bca'.replace(' ','')+'bfdcgbda'+'dbfegadd'
A=[[(0,69,1.4),(1.5,72,.48),(2,74,1.83)],[(.12,77,2.32),(2.5,76,.46),(3,74,.92)],[(0,72,1.92),(2,69,1.33),(3.5,67,.42)],[(0,64,2.4),(2.62,67,.35),(3,69,.46),(3.5,72,.43)],[(0,74,1.3),(1.5,69,.45),(2,65,1.85)],[(0,67,1.8),(2,70,.83),(3,74,.84)],[(0,72,1.44),(1.5,70,.45),(2,69,.88),(3,65,.9)],[(0,64,1.45),(1.55,65,.37),(2,64,.65),(3,61,.85)]]
B=[[(0,77,1.43),(1.5,76,.47),(2,74,.9),(3,69,.96)],[(0,72,.9),(1,69,.46),(1.5,72,.44),(2,77,1.94)],[(0,81,2.42),(2.5,79,.38),(3,77,.45),(3.5,76,.43)],[(0,79,1.65),(1.75,76,.6),(2.5,72,1.32)],[(0,70,1.38),(1.5,74,.42),(2,79,1.9)],[(0,77,1.8),(2,74,.7),(2.75,72,.19),(3,70,.85)],[(0,69,.95),(1,72,.92),(2,74,1.85)],[(0,76,1.43),(1.5,74,.43),(2,73,1.88)]]
for m,k in enumerate(seq):
 q=chords[k];j=m%8;power=np.interp(m,[0,7,13,21,24,31,36,40,44,47],[0,.14,.33,.58,.1,.79,1,.77,.15,0])
 v=43+power*31
 for x,val in [(.09,100),(3.92,0)]:events.append((at(m,x),2,0,64,val))
 note(0,0,q[0],v+5,3.74)
 pattern=[1,3,4,2,3,1,4] if j%2==0 else [1,2,3,4,3,5,3]
 for i,p in enumerate(pattern):
  if (m<4 or m>=43 or m in (24,25)) and i in (0,3,5,6):continue
  if m==47:break
  note(0,(i+1)*.5,q[p],v-9+(i%3)*3,.44)
 melody=(B if 16<=m<24 or 32<=m<40 else A)[j]
 if 24<=m<32:melody=[(0,q[3]+12,2.38),(2.5,q[4]+12,.4),(3,q[5]+12,.85)]
 if m>=44:melody=[[(0,70,1.7),(2,67,1.68)],[(0,64,1.4),(1.5,65,.4),(2,61,1.7)],[(0,62,2),(2.2,69,1.5)],[(.22,74,3.78)]][m-44]
 for x,n,l in melody:
  note(1,x+.035,n,v+15-3*x,l)
  if 32<=m<40:note(1,x+.056,n-12,v-5,l*.88)
  if 16<=m<24 or 30<=m<42:note(5,x+.02,n,43+power*24,l+.04)
 if m==47:
  for i,n in enumerate([45,50,53,57,64]):note(0,.04*i+.01,n,39,3.7)
 if 4<=m<46:
  note(2,0,q[2],43+power*28,2.43);note(2,2.5,q[3] if j%2 else q[1],39+power*24,1.48)
 if 7<=m<44:
  for i,n in enumerate(q[2:5]):note(3,.02*i,n+12,40+power*21,3.95)
  for i in range(16):events.append((at(m,i/4),2,3,11,int(46+power*48+16*np.sin(i*np.pi/16))))
 if 16<=m<24 or 27<=m<43:
  note(6,0,q[0],51+power*26,3.81)
  for i in range(8):note(4,i*.5,q[[2,4,3,4][i%4]],45+power*26-(i%2)*13,.28)
  if j in (0,4,7) or m>=31:note(8,0,q[0],58+power*37,1.45)
  if m in (31,35,39):
   for i in range(6):note(8,2.5+i*.25,38,47+7*i,.22)
 if 32<=m<41:
  note(7,0,q[3],66,3.64);note(7,.05,q[4],60,3.6)
N=int((grid[-1]+6)*R);y=np.zeros((N,2),'f');p=0
for t,typ,ch,n,v in sorted(events)+[(N/R,0,0,0,0)]:
 i=round(t*R)
 if i>p:write(s,i-p,y[p:].ctypes.data,0,2,y[p:].ctypes.data,1,2)
 (off(s,ch,n) if not typ else (on if typ==1 else cc)(s,ch,n,v));p=i
np.save('dry.npy',y)
