"""Nine hand-written experiments, drawn from their analytical solutions."""
from math import pi,cos,sin,radians,sqrt
from pathlib import Path
from functools import lru_cache
import subprocess,sys,tempfile
import numpy as np
if __package__:
 from . import spatial
else:
 import spatial
from PIL import Image,ImageDraw,ImageFont

# Each story changes one independent variable. A and B share all other inputs.
STORIES={
'beam':[
('Double the reach','Length','1 m','2 m','8× the deflection','Clamp two identical sections to a wall. Make the second beam twice as long.','Apply the same force to each free end. Watch the dotted line.','The longer beam bends eight times as far. Deflection scales with length cubed.'),
('Turn a plank upright','Depth','50 mm','100 mm','One eighth the deflection','Take a rectangular plank and double its depth while keeping its width fixed.','The same force pulls down on each tip. Which stays closer to level?','Doubling depth multiplies bending stiffness by eight. The deeper beam barely moves.'),
('Can width beat depth?','Width','40 mm','80 mm','Half the deflection','Use the same extra material. This time double the width instead of the depth.','We hold the length, depth and load constant. Compare the two readings.','Twice the width cuts bending in half. Depth had a much bigger effect.')],
'flight':[
('Which flies farther?','Angle','30°','60°','Same range, different arcs','Both balls leave at twenty meters per second. One flies at thirty degrees, the other at sixty.','The steep shot stays up longer. The shallow shot moves faster horizontally.','They land together in space, but at different times. The angles add to ninety degrees.'),
('Aim higher or lower?','Angle','45°','75°','45° goes twice as far','Launch at forty five and seventy five degrees. Which ball covers more ground?','Both shots return to launch height. We ignore air resistance.','Forty five degrees gives maximum range. The higher shot travels only half as far.'),
('Twice the launch speed','Speed','10 m/s','20 m/s','4× the range','Set both launchers to forty five degrees. Double the speed of the second ball.','The faster ball stays airborne twice as long and moves horizontally twice as fast.','Multiply those effects. Doubling launch speed gives four times the range.')],
'swing':[
('Which clock runs faster?','Length','0.5 m','2 m','4× length, 2× period','Start two pendulums together. The second string is four times as long.','Count complete trips back to the starting side. Ignore friction and air resistance.','The short pendulum cycles twice as fast. Period follows the square root of length.'),
('Does mass set the pace?','Mass','1 kg','4 kg','Same period','Two equal strings carry different masses. The second bob is four times heavier.','Release both from the same small angle. Does the heavier one pull ahead?','They stay in step. Greater inertia balances the greater pull of gravity.'),
('A clock on the Moon','Gravity','Earth','Moon','About 2.46× slower','Move an identical pendulum from Earth to the Moon. Keep its string one meter long.','The weaker pull on the Moon takes longer to reverse each swing.','A full cycle takes almost five seconds on the Moon. Gravity changes the clock.')]
}
KINDS=tuple(STORIES)+('film',)+tuple(spatial.STUDIES)
def episodes(kind,seed):
 if kind in spatial.STUDIES:return [(kind,0)]
 return [(k,i) for k in STORIES for i in range(3)] if kind=='film' else [(kind,(seed-1)%3)]
def title(kind,seed):
 if kind in spatial.STUDIES:return spatial.STUDIES[kind][0]+' | Steppe Lab 3D #Shorts'
 return 'Nine physics predictions in three minutes' if kind=='film' else STORIES[kind][(seed-1)%3][0]+' | Steppe Lab #Shorts'
def values(k,i):
 if k=='beam':
  return [1000*L**3/(3*200e9*(b*h**3/12))*1000 for L,b,h in [(1,.04,.05),[(2,.04,.05),(1,.04,.10),(1,.08,.05)][i]]]
 if k=='flight':
  return [v*v*sin(2*a)/9.81 for v,a in shots(i)]
 return [2*pi*sqrt(l/g) for l,g in clocks(i)]
def shots(i):
 return [[(20,pi/6),(20,pi/3)],[(20,pi/4),(20,radians(75))],[(10,pi/4),(20,pi/4)]][i]
def clocks(i):
 return [[(.5,9.81),(2,9.81)],[(1,9.81),(1,9.81)],[(1,9.81),(1,1.62)]][i]
@lru_cache(None)
def font(n):
 return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',n)
A='#66edcc';B='#ffb961';FG='#f4f8ff';M='#a1b3ce';BG='#0a1324'
@lru_cache(20)
def backdrop(k,i,wide):
 W,H=(1280,720) if wide else (720,1280)
 im=Image.new('RGB',(W,H),BG);d=ImageDraw.Draw(im)
 for x in range(0,W,40):d.line((x,0,x,H),'#101f35')
 for y in range(0,H,40):d.line((0,y,W,y),'#101f35')
 return im

def draw(k,i,t,chapter,wide):
 if k in spatial.STUDIES:return spatial.draw(k,t)
 im=backdrop(k,i,wide).copy();d=ImageDraw.Draw(im);W,H=im.size
 head,variable,a,b,result,*_=STORIES[k][i]
 def text(x,y,s,n,c=FG,limit=606,anchor='mm'):
  while n>12 and font(n).getlength(s)>limit:n-=1
  d.text((x,y),s,font=font(n),fill=c,anchor=anchor)
 def line(x,y,X,Y,c,w=3):d.line((x,y,X,Y),c,w)
 def disc(x,y,r,c):d.ellipse((x-r,y-r,x+r,y+r),fill=c)
 def orb(x,y,r,c):
  disc(x,y,r+4,'#162b42');disc(x,y,r,c);disc(x-r*.26,y-r*.3,r*.26,FG)
 cx=640 if wide else 348
 top=54 if wide else 111
 text(56,top,'STEPPE   /   LAB',23,A,anchor='lm')
 text(W-68,top,('0'+str(chapter+1)+'   /   09' if wide else 'EXPERIMENT   0'+str(i+1)),19,M,anchor='rm')
 text(cx,top+76,head,49,limit=W-150)
 x=74 if wide else 61;y=198 if wide else 293
 width=710 if wide else 574;height=376 if wide else 478
 d.rounded_rectangle((x-21,y-12,x+width+21,y+height),26,'#122440',outline='#294363',width=2)
 vals=values(k,i);unit={'beam':'mm','swing':'s','flight':'m'}[k]
 for j,col in enumerate((A,B)):
  text(x+width*(.24+.52*j),y+34,'AB'[j]+'   '+[a,b][j],28,col,245)
 if k=='beam':
  for j,col in enumerate((A,B)):
   L=(width-106)*(.5 if i==0 and j==0 else 1)
   Y=y+106+j*(height-140)*.53;X=x+36
   line(X,Y,X+L,Y,'#7187a6',1)
   for z in range(0,int(L),18):line(X+z,Y,X+z+9,Y,M,2)
   f=min(1,max(0,(t-3)/7));sag=vals[j]/max(vals)*74*f
   pts=[(X+L*u/80,Y+sag*(u/80)**2*(3-u/80)/2) for u in range(81)]
   d.line(pts,col,width=18 if i==1 and j else 10)
   d.rectangle((X-22,Y-35,X,Y+45),fill='#637892')
   yy=Y+sag
   line(X+L,yy-47,X+L,yy-9,col,4)
   d.polygon([(X+L-9,yy-18),(X+L+9,yy-18),(X+L,yy-4)],col)
   text(X+L-25,yy-33,str(round(1000*f))+' N',18,col,anchor='rm')
 elif k=='flight':
  X=x+16;Y=y+height-44;scale=min((width-37)/max(vals),(height-132)/20)
  line(X,Y,X+width-30,Y,M)
  for j,(v,angle) in enumerate(shots(i)):
   total=2*v*sin(angle)/9.81;s=min(total,max(0,(t-2)*.39))
   def pos(u):return X+scale*v*cos(angle)*u,Y-scale*(v*sin(angle)*u-4.905*u*u)
   col=[A,B][j];d.line([pos(s*h/100) for h in range(101)],col,4)
   orb(*pos(s),12-j*4,col)
  text(x+width/2,Y+22,'SIM TIME   %.2f s'%min(max(0,(t-2)*.39),max(2*v*sin(a)/9.81 for v,a in shots(i))),16,M)
 else:
  for j,(l,g) in enumerate(clocks(i)):
   X=x+width*(.24+.52*j);Y=y+94
   length=(height-155)*l/max(l for l,g in clocks(i))
   theta=.17*cos(2*pi*max(0,t-1)/vals[j])
   xx=X+length*sin(theta);yy=Y+length*cos(theta)
   line(X,Y,X,Y+length,'#3c5679',2);line(X-45,Y-5,X+45,Y-5,M,7)
   line(X,Y,xx,yy,FG);disc(X,Y,7,FG);orb(xx,yy,25 if j and i==1 else 17,[A,B][j])
 base=229 if wide else 848;mx=1040 if wide else 348;lim=390 if wide else 605
 text(mx,base,{'beam':'TIP DEFLECTION','flight':'RANGE','swing':'PERIOD'}[k],20,M)
 for j,v in enumerate(vals):
  text(mx+(-1 if j==0 else 1)*(98 if wide else 137),base+60,('%.2f '%v+unit if t>=11 else 'AB'[j]+'   ?'),34,[A,B][j],lim*.46)
 text(mx,base+139,result if t>=12 else 'Predict the result',40,FG,lim)
 text(mx,base+210,{'beam':'δ = F L³ / (3 E I)','flight':'R = v² sin(2θ) / g','swing':'T = 2π √(L / g)'}[k],31,A,lim)
 text(mx,base+262,{'beam':'I = b h³ / 12   ·   E = 200 GPa','flight':'Level ground   ·   No air drag','swing':'Small angles   ·   No friction'}[k],20,M,lim)
 text(cx,651 if wide else 1166,{'beam':'IDEAL CANTILEVER    /    BENDING EXAGGERATED','flight':'IDEAL PROJECTILE    /    SLOW MOTION','swing':'IDEAL PENDULUM    /    1× SPEED'}[k],17,M)
 line(60,H-44,W-60,H-44,'#273956',5);line(60,H-44,60+(W-120)*t/20,H-44,A,5)
 return im
def render(kind,seed,out):
 eps=episodes(kind,seed);wide=kind=='film';fps=24
 with tempfile.TemporaryDirectory() as tmp:
  path=Path(tmp);rate=24000;mix=np.zeros(rate*20*len(eps),np.float32)
  for chapter,(k,i) in enumerate(eps):
   for start,sentence in zip((.35,6.5,12.7),spatial.STUDIES[k][3:] if k in spatial.STUDIES else STORIES[k][i][5:]):
    (path/'speech.txt').write_text(sentence)
    raw=subprocess.check_output(['ffmpeg','-loglevel','error','-f','lavfi','-i','flite=textfile=speech.txt:voice=slt','-ar',str(rate),'-f','f32le','-'],cwd=tmp)
    voice=np.frombuffer(raw,dtype='<f4')
    if len(voice)>5.95*rate:
     voice=np.interp(np.linspace(0,len(voice)-1,int(5.95*rate)),np.arange(len(voice)),voice)
    offset=int(rate*(chapter*20+start))
    mix[offset:offset+len(voice)]=.77*voice/max(.01,max(abs(voice)))
   for sec,hz in [(0,440),(11,660),(11.18,880)]:
    u=np.arange(rate//2)/rate;off=int((chapter*20+sec)*rate)
    mix[off:off+len(u)]+=.12*np.sin(2*pi*hz*u)*np.exp(-10*u)
  (path/'mix.raw').write_bytes(mix.astype('<f4').tobytes())
  size='1280x720' if wide else '720x1280'
  cmd=f'ffmpeg -loglevel error -y -f rawvideo -pix_fmt rgb24 -s {size} -r {fps} -i - -f f32le -ar {rate} -ac 1 -i'.split()+[str(path/'mix.raw')]+'-c:v libx264 -preset veryfast -crf 18 -threads 2 -pix_fmt yuv420p -c:a aac -movflags +faststart'.split()+[str(out)]
  with subprocess.Popen(cmd,stdin=subprocess.PIPE) as p:
   for ch,(k,i) in enumerate(eps):
    for frame in range(20*fps):p.stdin.write(draw(k,i,frame/fps,ch,wide).tobytes())
  if p.returncode:raise RuntimeError('ffmpeg failed')
if __name__=='__main__':render(sys.argv[1],int(sys.argv[2]),sys.argv[3])
