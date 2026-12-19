from PIL import Image,ImageDraw,ImageFont,ImageFilter
import numpy as np, math,random,subprocess,wave
from math import sin,cos,pi
import sys,json
from pathlib import Path
root=Path(__file__).resolve().parent
seed,num,theme,duration,intro,music,course,level,camera=map(int,sys.argv[1:10])
roster=sys.argv[10]
data=json.loads(subprocess.check_output(['node',str(root/'web/director.js'),str(seed),str(num),str(duration),str(2*intro),str(course),str(level),str(camera),roster]))
N=duration*30
np.random.seed(seed)
S=44100;mix=np.zeros(int(S*N/30))
def note(t,f,a,L=.25,drop=0,noise=False):
 j=int(t*S);b=mix[j:j+int(L*S)];s=np.arange(len(b))/S
 b+=a*np.exp(-5*s/L)*np.minimum(1,s*900)*(np.random.randn(len(s)) if noise else np.sin(2*pi*(f*s+drop*(1-np.exp(-s*32)))))
for k in range(0 if music==2 else duration*8):
 t=k*.125
 if k%4==0:note(t,51,.54,.42,4)
 if k%8==4:note(t,0,.16,.17,noise=True)
 if k%2==0:note(t,0,.057,.08,noise=True)
 f=[55,43.65,65.41,49][k//16%4]*(.8 if music==1 else 1)
 if k%4 in (1,3):note(t,f*2,.2,.28);note(t,f*2.01,.1,.25)
 if k%8 in (0,3,6):note(t,f*[8,12,16,12][k//2%4],.13,.53)
for t,i,kind in data['events']:
 if kind=='hit':
  note(t,75,.32,.17,3);note(t,0,.11,.08,noise=True)
 elif kind=='jump':
  x=np.arange(int(S*.46))/S
  mix[int(t*S):int(t*S)+len(x)]+=.12*np.sin(pi*x/.46)**2*(np.sin(2*pi*(150*x+850*x*x))+.45*np.sin(2*pi*(1360*x-890*x*x))+.23*np.random.randn(len(x)))
 else:
  for j,f in enumerate([440,554,659,880,1108,1318]):note(t+j*.1,f,.24,.9)
  for j in range(125):note(t+.08+np.random.rand()*1.8,0,.055+np.random.rand()*.1,.07,noise=True)
mix[-S:] *= np.linspace(1,0,S)
with wave.open('beat.wav','wb') as w:w.setparams((1,2,S,0,'NONE',''));w.writeframes((np.tanh(mix)*31000).astype('<i2').tobytes())
from functools import lru_cache
@lru_cache(None)
def font(k):return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',k)
emoji=ImageFont.truetype('/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf',109)
@lru_cache(256)
def sticker(text,size):
 tile=Image.new('RGBA',(160,160))
 ImageDraw.Draw(tile).text((80,80),text,font=emoji,anchor='mm',embedded_color=True)
 return tile.resize((size,size),Image.Resampling.LANCZOS)
import ctypes as ct
render=ct.CDLL(str(root/"neon.so")).render
render.argtypes=[ct.c_void_p,ct.c_void_p,ct.c_int]+[ct.c_float]*4+[ct.c_int]*3+[ct.c_float]*2+[ct.c_int]
arr=np.empty((1280,720,3),np.uint8)
proc=subprocess.Popen('ffmpeg -loglevel error -y -f rawvideo -pix_fmt rgb24 -s 720x1280 -r 30 -i - -i beat.wav -c:v libx264 -threads 2 -preset veryfast -crf 17 -pix_fmt yuv420p -c:a aac -movflags +faststart NeonRace_3D.mp4'.split(),stdin=subprocess.PIPE)
for frame,shot in enumerate(data['frames']):
 objs=np.array(shot['objects'],np.float32)
 render(arr.ctypes.data,objs.ctypes.data,len(objs),shot['cam'],shot['ang'],shot['yaw'],shot['dist'],num,theme,shot['finish'],shot['bend'],shot['center'],shot['gaps'])
 im=Image.fromarray(arr);d=ImageDraw.Draw(im)
 for kind,x,y,k,v,*color in shot['hud']:
  if kind=='b':
   d.rounded_rectangle((x,y,x+k,y+v),k/2 if k==v else min(22,v/2),color[0])
  elif kind=='t':
   d.text((x,y),v,font=font(round(k)),fill=color[0],anchor='mm')
  else:
   size=max(1,round(k*1.17))
   icon=sticker(v,size)
   im.paste(icon,(round(x-size/2),round(y-size/2)),icon)
 if frame%15==0:print(frame*100//N,flush=True)
 proc.stdin.write(im.tobytes())
proc.stdin.close();sys.exit(proc.wait())
