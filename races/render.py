from PIL import Image,ImageDraw,ImageFont,ImageFilter
import numpy as np, math,random,subprocess,wave
from math import sin,cos,pi
import sys,json
from pathlib import Path
root=Path(__file__).resolve().parent
seed,num,theme,duration,intro,music=map(int,sys.argv[1:])
data=json.loads(subprocess.check_output(['node','-e','console.log(JSON.stringify(require(process.argv[1])(+process.argv[2],+process.argv[3],+process.argv[4])))',str(root/'web/sim.js'),str(seed),str(num),str(duration)]))
C=['#ff3273','#27ddff','#ffc229','#65fc92']
F=data['finish']
N=duration*30
start=intro*60
end=N-54
raw=data['hist']
def sample(frame):return min(1,max(0,(frame-start)/(end-start)))*(len(raw)-1)
hist=[raw[round(sample(i))] for i in range(N)]
win=max(range(num),key=lambda i:hist[end][i][1])
pins=data['pins']
def pos(p,t):return p[0]+p[3]*sin(t*4+p[4]),p[1]+p[5]*cos(t*4+p[4])
hits=[(int((end-start)*sec*60/(len(raw)-1)),i,0,0) for sec,i in data['events']]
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
for n,i,x,y in hits:
 if n<end:note((start+n)/30,500+i*115,.22,.17,2)
for i,f in enumerate([440,554,659,880,1108,1318]):note(end/30+i*.1,f,.24,.9)
mix[-S:] *= np.linspace(1,0,S)
with wave.open('beat.wav','wb') as w:w.setparams((1,2,S,0,'NONE',''));w.writeframes((np.tanh(mix)*31000).astype('<i2').tobytes())
def rgb(c):return np.array(bytes.fromhex(c[1:]).hex() and list(bytes.fromhex(c[1:])))
fonts={i:ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',i) for i in [19,23,30,39,53,90]}
def label(x,y,a,k,c='white'):d.text((x,y),a,font=fonts[k],fill=c,anchor='mm')
import ctypes as ct
render=ct.CDLL(str(root/"neon.so")).render
render.argtypes=[ct.c_void_p,ct.c_void_p,ct.c_int]+[ct.c_float]*4+[ct.c_int]*3
arr=np.empty((1280,720,3),np.uint8)
proc=subprocess.Popen('ffmpeg -loglevel error -y -f rawvideo -pix_fmt rgb24 -s 720x1280 -r 30 -i - -i beat.wav -c:v libx264 -threads 2 -preset veryfast -crf 17 -pix_fmt yuv420p -c:a aac -movflags +faststart NeonRace_3D.mp4'.split(),stdin=subprocess.PIPE)
for frame in range(N):
 n=round(sample(frame))/2;h=hist[frame];lead=max(y for x,y in h);cam=min(lead-45+235*max(0,1-n/50),F-220)
 objs=np.array([[x,y,30,0] for x,y in h]+[[*pos(p,n/30),p[2],p[3]] for p in pins if abs(p[1]-cam)<1700],np.float32)
 center=sum(y for x,y in h)/num
 cam=min(.55*lead+.45*center+85+155*max(0,1-n/35),F-270)
 render(arr.ctypes.data,objs.ctypes.data,len(objs),cam,.65+.14*cos(frame*.035),.108*sin(n*.034),1090-100*cos(frame*.051),num,theme,F)
 im=Image.fromarray(arr);d=ImageDraw.Draw(im)
 d.rounded_rectangle((46,56,674,166),27,'#070e27',outline='#28639b',width=2)
 label(200,94,'NEON  /  RUSH',30);label(572,94,str(min(100,int(lead/F*100)))+' %',23,'#6ef6ee')
 d.rounded_rectangle((75,132,645,140),4,'#344364')
 for i,(x,y) in enumerate(h):
  a=75+min(1,y/F)*570;d.ellipse((a-10,126,a+10,146),C[i])
 if frame<start:
  d.rounded_rectangle((72,262,648,455),35,'#080f25',outline='#45e3ff',width=3)
  label(360,327,'КТО ПЕРВЫЙ?',53)
  for i in range(num):
   a=int(360+(i-(num-1)/2)*98);d.ellipse((a-26,378,a+26,430),C[i]);label(a,404,str(i+1),23,'#080f25')
  label(360,567,str(3-frame//20),90)
 elif end<=frame<end+18:
  label(360,920,'ФОТОФИНИШ',39)
 elif frame>=end+18:
  for j in range(105):
   a=(j*317+sin(n*.1+j)*45)%720;b=((frame-end)*(9+j%12)-j*7)%1700-320
   d.rectangle((a,b,a+7,b+14),C[j%4])
  d.rounded_rectangle((72,740,648,1015),35,'#080f25',outline=C[win],width=4)
  label(360,805,'ПОБЕДИТЕЛЬ',39);label(360,920,'№ '+str(win+1),90,C[win])
 if frame%15==0:print(frame*100//N,flush=True)
 proc.stdin.write(im.tobytes())
proc.stdin.close();sys.exit(proc.wait())
