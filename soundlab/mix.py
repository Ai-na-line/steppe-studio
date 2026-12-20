import numpy as np, subprocess as sp
from scipy.signal import butter,sosfilt,fftconvolve
import sys
from scipy.io.wavfile import read
name=sys.argv[1]
y=sum(read(name+'_'+part+'.wav')[1]*level for part,level in zip(['Rhythm','Melody','Reply'],[.81,1.03,.96]))
R=44100
def band(x,lo,hi):return sosfilt(butter(2,[lo,hi],fs=R,btype='bandpass',output='sos'),x,axis=0).astype('f')
y=band(y,33,14600)
y+=.21*band(y,70,190)-.19*band(y,1600,4100)
r=np.random.default_rng(32);t=np.arange(R*4)/R
z=y.copy()
for j in range(2):
 h=band(r.normal(size=len(t)),145,5300)*np.exp(-2.85*t)*(1-np.exp(-30*np.maximum(t-.032,0)))
 h=h.astype('f')/np.linalg.norm(h)
 for i,level in enumerate([.33,.23,.19,.11]):
  h[int(R*(.014+i*.018+j*.004))]+=level
 z[:,j]+=.51*fftconvolve(.32*y[:,j]+.68*y[:,1-j],h)[:len(y)]
a=np.array([x.std() for x in np.array_split(z,86)])
gain=np.interp(np.arange(len(z)),(np.arange(86)+.5)*len(z)/86,8*(.012/np.maximum(a,.003))**.52)
z=np.tanh(z*gain[:,None]);z[-R*3:]*=np.linspace(1,0,R*3)[:,None]
z*=.79/abs(z).max()
sp.run(['ffmpeg','-v','error','-y','-f','f32le','-ar','44100','-ac','2','-i','-','-c:a','pcm_s24le',name+'.wav'],input=z.astype('f').tobytes(),check=True)
sp.run(['ffmpeg','-v','error','-y','-i',name+'.wav','-b:a','320k','-metadata','title=Amberlight '+name,'-metadata','artist=Steppe Music','Amberlight_'+name+'.mp3'],check=True)
