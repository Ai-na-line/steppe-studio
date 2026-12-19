"""Original 12-second vertical puzzles. Each answer follows from the generated scene."""
import sys,random,subprocess,wave,tempfile,math
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from math import sin,cos,pi
W,H=720,1280
mint='#73ffce'; gold='#ffcc57'; coral='#ff6487'; white='#f4f7ff'; dark='#0b1129'
@lru_cache(None)
def font(size):
 return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',size)
def ease(x):
 x=max(0,min(1,x));return x*x*(3-2*x)
def plan(kind,seed):
 r=random.Random(seed)
 if kind=='odd':
  size=r.choice([5,6,7]);idx=r.randrange(size**2)
  return size,idx,r.randrange(4),r.randrange(3)
 if kind=='track':
  order=list(range(3));ball=r.randrange(3);swaps=[]
  for j in range(8):
   a,b=r.sample(range(3),2)
   swaps.append((order[:],a,b));order[a],order[b]=order[b],order[a]
  return ball,swaps,order
 a,b,c=r.sample(range(2,10),3)
 return a,b,c,r.choice([True,False])
def render(kind,seed,out):
 p=plan(kind,seed)
 y,x=np.ogrid[:H,:W]
 glow=np.exp(-((x-340)**2+(y-600)**2)/220000)
 base=Image.fromarray(np.uint8([8,11,29]+glow[:,:,None]*[24,30,66]))
 stars=random.Random(seed).sample(range(720*1280),170)
 for s in stars:base.putpixel((s%720,s//720),(62,76,122))
 def text(x,y,s,k,color=white):
  while d.textlength(str(s),font=font(k))>602:k-=1
  d.text((x,y),str(s),fill=color,font=font(k),anchor='mm')
 def disc(x,y,r,c):d.ellipse((x-r,y-r,x+r,y+r),fill=c)
 def tile(x,y,w,h,c,r=21):d.rounded_rectangle((x-w/2,y-h/2,x+w/2,y+h/2),r,fill=c)
 def shape(i,x,y,k=26):
  if i==0:disc(x,y,k,coral)
  if i==1:d.polygon([(x,y-k),(x+k,y+k),(x-k,y+k)],mint)
  if i==2:tile(x,y,2*k,2*k,gold,6)
 def frame(t):
  nonlocal d
  im=base.copy();d=ImageDraw.Draw(im)
  reveal=t>=9
  text(360,115,'STEPPE    /    '+{'track':'FOCUS','odd':'VISION','logic':'LOGIC'}[kind]+'    •    '+str(seed),24,mint)
  text(360,219,{'track':'Где золотой шар?','odd':'Найди отличие','logic':'Чему равен ответ?'}[kind],52)
  tile(360,302,592,10,'#313a60')
  w=max(1,592*(1-t/9));tile(64+w/2,302,w,10,gold if t>6 else mint,4)
  if kind=='odd':
   n,idx,angle,style=p;step=564/n
   for j in range(n*n):
    x=360+(j%n-(n-1)/2)*step;y=650+(j//n-(n-1)/2)*step
    focus=reveal and j==idx
    if focus:disc(x,y,.49*step,gold)
    r=step*.32
    disc(x,y,r,dark if focus else [mint,coral,gold][style]);disc(x,y,.69*r,dark)
    a=pi/2*(angle+(j==idx))+.13*sin(t*3)
    disc(x+cos(a)*.82*r,y+sin(a)*.82*r,r*.25,dark)
   answer=f'Ряд {idx//n+1}  ·  Место {idx%n+1}'
   prompt='У какого кольца другой разрыв?'
  elif kind=='track':
   ball,swaps,order=p;u=max(0,min(8,(t-1.3)/.89))
   before,a,b=swaps[min(7,int(u))];f=ease(u-min(7,int(u)))
   for i in range(3):
    x=160+i*200;tile(x,840,118,62,'#273258');text(x,840,i+1,34)
   for i,identity in enumerate(before):
    direction=1 if i==a else -1 if i==b else 0
    x=160+200*(i+direction*(b-a)*f);y=640+direction*155*sin(pi*f)
    lift=140*max(1-ease((t-.65)/.6),ease((t-9)/.38))
    if identity==ball:
     disc(x,y+42,39,'#aa641e');disc(x,y+37,36,gold);disc(x-10,y+23,10,white)
    y-=lift
    d.polygon([(x-55,y-77),(x+55,y-77),(x+80,y+80),(x-80,y+80)],'#387be0')
    d.polygon([(x-47,y-66),(x-20,y-66),(x-34,y+74),(x-68,y+74)],'#579aff')
    tile(x,y+78,175,20,mint,10);tile(x,y-73,115,18,'#89c4ff',9)
   answer='Стакан № '+str(order.index(ball)+1);prompt='Следи за шаром'
  else:
   a,b,c,mul=p
   for row,(i,j,val) in enumerate([(0,0,a+a),(0,1,a+b),(1,2,b+c)]):
    y=421+row*124;tile(360,y,560,105,'#192548')
    shape(i,159,y);text(235,y,'+',42);shape(j,312,y);text(407,y,'=',42);text(524,y,val,48)
   y=844
   for i in range(3):shape(i,120+i*148,y)
   text(194,y,'+',38);text(342,y,'×' if mul else '−',38);text(532,y,'= ?',43)
   answer=f'{a} + {b} '+('×' if mul else '−')+f' {c} = '+str(a+b*c if mul else a+b-c)
   prompt='Сначала найди значение фигур'
   if reveal:
    for i,v in enumerate([a,b,c]):text(120+i*148,909,v,30)
  tile(360,1044,610,109,mint if reveal else '#222e52')
  text(360,1044,answer if reveal else prompt,38 if reveal else 31,dark if reveal else white)
  text(360,1159,'ОТВЕТ' if reveal else str(math.ceil(9-t))+' СЕК',24,gold)
  return im.tobytes()
 d=None
 with tempfile.TemporaryDirectory() as tmp:
  rate=44100;mix=np.zeros(rate*12)
  for j in range(48):
   t=np.arange(rate//4)/rate;freq=[196,247,294,370,330,294,247,220][(j+seed)%8]
   if j>=36:freq=[392,494,587,784][j%4]
   wavelet=.17*np.sin(2*pi*freq*t)*np.exp(-14*t)
   if j%2==0:wavelet+=.31*np.sin(2*pi*(53*t+3*(1-np.exp(-38*t))))*np.exp(-18*t)
   mix[j*len(t):(j+1)*len(t)]=wavelet*np.minimum(1,t*500)
  wav=Path(tmp)/'score.wav'
  with wave.open(str(wav),'wb') as w:
   w.setparams((1,2,rate,0,'NONE',''));w.writeframes((mix*30000).astype('<i2').tobytes())
  cmd='ffmpeg -loglevel error -y -f rawvideo -pix_fmt rgb24 -s 720x1280 -r 30 -i - -i'.split()+[str(wav)]+'-c:v libx264 -threads 2 -preset veryfast -crf 18 -pix_fmt yuv420p -c:a aac -movflags +faststart'.split()+[str(out)]
  with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
   for i in range(360):proc.stdin.write(frame(i/30))
  if proc.returncode:raise RuntimeError('encode failed')
if __name__=='__main__':render(sys.argv[1],int(sys.argv[2]),sys.argv[3])
