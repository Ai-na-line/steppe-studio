import numpy as np, subprocess as sp, random,sys
from scipy.signal import butter,sosfilt,fftconvolve
from functools import lru_cache
from numpy import sin,exp,pi
S=44100
songs=[
('Quiet_Circuit',84,48,50,[0,5,2,6,0,5,4,3],[9,11,12,9,8,6,7,4,9,12,14,13,11,9,8,7]),
('After_Hours',110,64,45,[0,0,5,5,2,2,6,4],[7,7,9,11,10,9,7,6,7,9,12,11,9,8,6,4]),
('Velvet_Rain',76,40,48,[3,6,2,5,1,4,0,0],[11,10,8,7,6,8,9,11,12,11,9,8,7,6,4,7]),
('Glass_Tide',122,72,47,[0,2,3,5,0,6,3,4],[9,11,12,14,13,11,9,8,7,6,9,11,8,6,4,7]),
('Redline',144,80,41,[0,0,1,0,5,5,4,1],[7,8,7,4,7,11,8,7,12,11,8,7,4,3,1,0])]
def filt(x,f,mode='lowpass'):return sosfilt(butter(2,f,fs=S,btype=mode,output='sos'),x).astype('f')
def make(k):
 name,bpm,N,key,prog,hook=songs[k];B=60/bpm;L=int((N*4*B+4)*S)
 out=np.zeros((L,2),'f');wet=np.zeros_like(out);rng=np.random.default_rng(97+k);r=random.Random(k)
 def pitch(d):return key+12*(d//7)+([0,1,3,5,7,8,10] if k==4 else [0,2,3,5,7,8,10])[d%7]
 @lru_cache(190)
 def tone(v,n,len16):
  D=len16*B/4;t=np.arange(int(S*(D+(.08 if v in 'bksh' else .65))),dtype='f')/S
  a=2*pi*440*2**((n-69)/12)*t
  noise=rng.standard_normal(len(t),dtype='f');att=.006;rel=.115
  if v=='k':
   x=sin(2*pi*((47+3*k)*t+1.95*(1-exp(-38*t))))*exp(-9*t)+noise*.17*exp(-450*t);att=.0004
  elif v=='s':
   x=(.56*filt(noise,1350,'highpass')+sin(t*1190)*exp(-19*t))*(exp(-18*t)+.5*exp(-abs(t-.026)*155));att=.001
  elif v=='h':x=filt(noise,7700,'highpass')*exp(-2.8*t/D);att=.0008
  elif v=='b':
   x=sin(a-.22*exp(-50*t))+.29*sin(2*a)+.11*sin(3*a)
   if k==4:x=np.tanh(2.6*x)*.87
   rel=.044
  elif v=='p':
   x=(sin(a)+.47*sin(2.003*a)+.16*sin(3*a))*.53+.48*sin(.996*a+.23*sin(22*t))+.29*sin(1.006*a)
   att=.23;rel=.22
  elif v=='e':
   x=sin(a+.65*sin(2.001*a)*exp(-4*t))*exp(-1.8*t)+.28*sin(a*1.003)*exp(-1.2*t)+.12*sin(4.01*a)*exp(-6*t)
  elif v=='l':
   x=(sin(a+.08*sin(t*32))+.45*sin(.995*a)+.26*sin(a*2.004)+.18*sin(3*a)+.1*sin(5*a))*exp(-1.6*t);att=.019
  elif v=='c':x=(sin(a)+.64*sin(1.48*a)+.33*sin(2*a)+.2*sin(3.06*a))*exp(-9*t)
  else:x=sin(a+1.6*sin(2*a)*exp(-16*t))*exp(-6*t)+.38*sin(2.006*a)*exp(-10*t)
  return (x*(1-exp(-t/att))*exp(-np.maximum(t-D,0)/rel)).astype('f')
 def hit(v,b,dur,n,vol,pan=0,send=.18):
  i=int(S*B*b);x=tone(v,n,round(dur*4))[:L-i]*vol*r.uniform(.92,1.04)
  for c,j in enumerate([-1,1]):
   y=x*(1+pan*j)**.5;out[i:i+len(y),c]+=y
   if send:wet[i:i+len(y),c]+=y*send
 for m in range(N):
  t=m*4;u=m/N;drop=N//2<=m<N//2+4;full=4<=m<N-4 and not drop
  root=prog[m%8];ch=[pitch(root+i) for i in [0,2,4,6]]
  ch=[x+12 if x<54 else x for x in ch]
  if k!=4 or not full:
   for j,x in enumerate(ch):hit('p',t+.018*j,3.75,x,[.071,.062,.041,.052,.049][k],(-1)**j*.58,.54)
  if k in (0,2):
   for offset in ([0,2.75] if k==0 else [0,1.68,3.17]):
    for j,x in enumerate(sorted(ch)):hit('e',t+offset+j*.022,1.5 if offset==0 else .5,x,.103 if offset==0 else .054,j*.24-.36,.4)
  if k in (1,3) or k==0 and full:
   for j in range(8):
    if k==3 and j%2==0 or drop and j%2:continue
    x=ch[([0,2,1,3,2,0,3,1][j]+m//8)%4]
    hit('a',t+j*.5,.5,x+12,.086 if k else .048,sin(j*2.4)*.65,.52)
  if full or m>=2 and m<4:
   bn=pitch(root)-12
   if bn<29:bn+=12
   pattern=[[(0,2.5),(3,.75)],[(0,.75),(.75,.5),(1.5,1),(2.75,.5),(3.5,.5)],[(0,1.5),(2.18,.75),(3.5,.5)],[(.5,.5),(1.5,.5),(2.5,.5),(3.5,.5)],[(0,1.25),(1.5,.5),(2.75,.75),(3.5,.5)]][k]
   for j,(o,d) in enumerate(pattern):hit('b',t+o,d,bn+(12 if j==1 and m%2 and k!=3 else 0),.275,0,0)
  if full:
   kicks=[[0,2.5],[0,1,2,3],[0,1.68,2.5],[0,1,2,3],[0,1.5,2.75,3.5]][k]
   for o in kicks:hit('k',t+o,.75,0,.41 if k in (0,2) else .68,0,0)
   for o in ([2] if k in [0,4] else [1,3]):hit('s',t+o+.018,.75,0,.155 if k==0 else .28,.06,.19)
   for j in range(8):
    hit('h',t+j*.5+(.065 if k==2 and j%2 else 0),.5 if j%2 and k==3 else .25,0,.087 if j%2 else .039,.3*(-1)**j,.08)
   if m%8==7:
    for j in range(4):hit('s' if k in (1,4) else 'h',t+3+j*.25,.25,0,.055+j*.026,-.4+j*.2)
  if m<4 or (m//4)%4!=1 or k==4:
   offsets=[[0,1.5,2.25,3.5],[0,.75,2,2.75],[.18,1.68,2.5,3.18],[.5,1.25,2.5,3.25],[0,.75,1.5,3]][k]
   for j,o in enumerate(offsets):
    if m%4==3 and j>1 or drop and j%2:continue
    d=hook[m%4*4+j]
    if m>=N//2+4 and m<N-4 and m%8>=4:d=hook[15-(m%4*4+j)]+2
    if m==N-1:d=7
    hit('el eac'.replace(' ','')[k],t+o,1.5 if j==0 else .75,pitch(d)+(12 if k==4 else 0),[.137,.137,.158,.228,.205][k],.09,.55)
    if m==N-1:break
  if m%8==7:
   a=int((t+2)*B*S);z=int(2*B*S);y=filt(rng.normal(size=z),3500,'highpass')*np.linspace(0,.041,z)**1.2;out[a:a+z]+=y[:,None]
 for c in range(2):
  h=rng.standard_normal(S*2,dtype='f')*np.exp(-np.arange(S*2,dtype='f')/S*3.1);h[:1200]=0;h/=np.linalg.norm(h)
  v=filt(filt(wet[:,1-c],340,'highpass'),5500)
  out[:,c]+=fftconvolve(v,h)[:L]*.61
  for j in [1,2,3]:
   delay=int(S*B*(.75+.25*c)*j);out[delay:,c]+=v[:-delay]*.54**j
 out[-S*4:]*=np.linspace(1,0,S*4)[:,None]
 out=np.tanh(out*1.43)
 sp.run(['ffmpeg','-loglevel','error','-y','-f','f32le','-ar',str(S),'-ac','2','-i','-','-af','loudnorm=I=-15:TP=-2:LRA=10','-ar','44100','-b:a','256k','-metadata','title='+name.replace('_',' '),'-metadata','artist=Steppe Music',name+'.mp3'],input=out.tobytes(),check=True)
 print(name,flush=True)
if __name__=='__main__':
 make(int(sys.argv[1]))
