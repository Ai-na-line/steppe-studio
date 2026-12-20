import numpy as np, ctypes as c, random, subprocess, os
from scipy.signal import fftconvolve, butter,sosfilt
from ctypes.util import find_library
R=44100
import argparse
arg=argparse.ArgumentParser()
arg.add_argument('--take',choices=['Air','Fire'],default='Air')
arg.add_argument('--variation',type=float,default=.65)
arg.add_argument('--seed',type=int,default=25)
args=arg.parse_args()
assert 0<=args.variation<=1
name=args.take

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
for ch in range(8):
 synth('program_change',I,I)(s,ch,25 if ch<5 or ch==6 else 24)
 cc(s,ch,10,[55,51,46,43,44,78,54,87][ch])
rng=random.Random(37);events=[]
seq='ecgb'+'ecgdacbe'+'ecgdacbb'+'gcgedcab'+'acegacbb'+'gcgedcab'+'ecgdacbe'+'acbe'
chords=dict(e=[40,47,52,55,59],c=[48,52,55,59,64],g=[43,50,55,59,62],d=[50,57,62,66,69],a=[45,52,57,60,64],b=[47,51,57,59,66])
A=['0:71 2:67 3:66 4:64','0:67 3:64 5:62','0:59 1:62 3:67 4.5:69','0:66 3:62 5:64','0:60 2:64 3:69 5:71','0:72 2:71 3:67 4:64','0:66 2:64 3:63 5:59','0:64 4:66 5:67']
B=['0:74 2:71 3:67 5:71','0:72 1:71 2:67 3:64 5:67','0:71 1.5:69 2:67 3:74 5:76','0:79 3:78 4:76 5:71','0:74 2:69 3:66 4:69','0:67 2:71 3:72 4.5:71','0:69 2:67 3:64 5:66','0:63 3:66 4:71 5:72']
C=['0:64 3:60','1:59 3:55 5:59','0:64 3:67 5:66','0:62 2:59 3:55','0:57 1:60 3:64 5:67','0:72 3:67 4:71 5:72','0:74 2:72 3:71 4:69','0:66 2:64 3:63 4:66 5:69']
lines=['','3:64 5:67','0:62 4:59','0:63 5:66']+A+A[:7]+['0:63 2:66 3:69 5:71']+B+C+B+A+['0:69 3:64','0:67 2:64 4:62','0:63 3:59','0.6:64']
seq=seq[:44]+'caegdcab'+'ecgabbee'+seq[44:]
lines[44:44]=['0:64 2:67 4:72','0:71 1:69 3:64','0:67 3:71 5:74','0:79 4:74','0:78 3:74 4:69','0:76 2:74 3:72 5:67','0:69 2:72 3:76','0:75 2:71 3:66','0:67 1:71 3:76','0:72 3:71 5:67','0:74 3:71','0:69 3:64 4:60','0:59 2:63 4:66','0:69 3:66 5:63','0:64 3:59','0:55 3:59 5:62']
# replace bars 29-44 only
marks=[]
time=.35
for ix,k in enumerate(seq):
 marks.append(time)
 first=len(events)
 duet=44<=ix<60
 m=(ix if ix<44 else ix-16 if ix>=60 else 12+ix-44)
 lead=6 if duet else 5
 q=chords[k]
 pace=np.interp(m,[0,4,12,20,26,28,35,36,42,44,51,55],[58,68,73,77,76,60,74,80,78,70,65,44])
 beat=20/(pace+rng.uniform(-1,1)-(5 if m in (3,11,19,27,43,50,54) else 0))
 amp=np.interp(m,[0,11,19,26,28,34,38,43,48,55],[46,57,64,73,44,62,78,65,55,39])
 def pick(ch,x,n,v,d):
  t=time+x*beat+rng.uniform(-.009,.009)
  events.append((t,ch,n,int(v+rng.uniform(-4,4)),min(time+6*beat-.012+(1.8 if m==55 else 0),t+d*beat)))
 pattern=[[0,2,3,1,4,3],[0,1,3,4,2,3],[0,2,4,1,3,2]][m%3]
 if 28<=m<32:pattern=[0,1,3]
 if m==55:pattern=[0]
 for i,j in enumerate(pattern):
  pick(j,i,q[j],amp+(6 if i==0 else -7),2.88 if i==0 else 1.85)
 if 20<=m<28 or 36<=m<44 or m==55:
  for j in range(1,5):pick(j,.047*j,q[j],amp-14,8 if m==55 else .86)
  if m!=55:
   for j in (4,3,2):pick(j,4.49+(4-j)*.038,q[j],amp-22,.42)
 notes=[tuple(map(float,z.split(':'))) for z in lines[ix].split()]
 for l,(x,n) in enumerate(notes):
  end=notes[l+1][0] if l+1<len(notes) else 6
  if l==0 and m in (8,16,20,23,32,36,39,46):
   pick(lead,x,int(n)-2,amp+3,.22);x+=.27
  pick(lead,x+.042,int(n),amp+17-(4 if l else 0),end-x-.083)
  if 36<=m<43 and l==0:pick(7,x+.1,int(n)-12,amp-13,2.4)
 if m in (7,10,13,17,22,25,29,31,37,41,45,49,51):
  for j in [0,1,2]:pick(5 if duet else 6,3.25+j*.84,q[4-j]+12,amp-8,.8)
 if 28<=ix<44:
  # Keep the baseline RNG state, so edits do not move later notes.
  saved=rng.getstate()
  rng.seed(args.seed*100+ix)
  del events[first:]
  a=ix-28
  high=[69,67,64,62,64,67,66,63,74,76,74,71,69,67,64,66][a]
  answer=[72,71,67,71,69,72,74,71,79,79,83,79,78,76,72,75][a]
  if name=='Air':
   for j,x in enumerate([0,.61,1.18,3.05,4.06]):
    pick([0,1,2,3,4][j],x,q[j],amp-9-(j%2)*5,3.7)
   pick(5,.06,high,amp+19,2.75)
   if a%4!=3:
    pick(6,3.17,answer,amp+2,2.54)
    if rng.random()<args.variation:pick(7,4.74,q[3]+12,amp-11,1.15)
   if a>=8:pick(7,.18,high-12,amp-4,2.65)
  else:
   for j,x in enumerate([0,1.55,3,4.53]):
    order=range(5) if j%2==0 else [4,3,2]
    for h,u in enumerate(order):pick(u,x+.029*h,q[u],amp+(0 if j%2==0 else -14),1.19 if j%2==0 else .45)
   for j,(x,n) in enumerate([(0,high),(1.49,answer),(2.23,high),(3,answer),(5,high)]):
    if j==2 and rng.random()>args.variation:continue
    pick(5,x+.04,n,amp+19-3*(j%2),[1.32,.58,.59,1.84,.86][j])
   if a%2==0:pick(6,3.18,answer-12,amp,2.52)
  rng.setstate(saved)
 time+=beat*6
ordered=[];last={}
for start,ch,n,v,end in sorted(events,reverse=True):
 end=min(end,last.get((ch,n),end+1)-.006);last[ch,n]=start
 if end>start:ordered.extend([(start,1,ch,n,v),(end,0,ch,n,0)])
N=int((time+4)*R)
print(name,marks[28],marks[44])
for label,chs in [('Rhythm',range(5)),('Melody',[5]),('Reply',[6,7])]:
 y=np.zeros((N,2),'f');p=0
 for t,typ,ch,n,v in sorted(ordered):
  if ch not in chs:continue
  i=round(t*R)
  if i>p:write(s,i-p,y[p:].ctypes.data,0,2,y[p:].ctypes.data,1,2)
  if typ:on(s,ch,n,v)
  else:off(s,ch,n)
  p=i
 write(s,N-p,y[p:].ctypes.data,0,2,y[p:].ctypes.data,1,2)
 from scipy.io.wavfile import write as wav
 wav(name+'_'+label+'.wav',R,y)
