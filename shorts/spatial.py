"""Perspective tabletop demonstrations. Axes x across, y back, z up."""
from math import sin,cos,atan,sqrt,pi,degrees,radians
from functools import lru_cache
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
import ctypes as ct

STUDIES={
'bridge':('One support lost','FREE ROTATION','SLENDER DECK  /  FIXED HINGE',
 'A bridge deck has two supports. The left end can turn. What if the right support disappears?',
 'Gravity rotates the deck around its hinge. Watch the angle as the free end falls.',
 'At vertical, the deck moves fastest. This model stops there. A real bridge can also bend and break.'),
'quake':('Same shake. Less sway?','PEAK ROOF DRIFT','ONE MODE  /  MOTION MAGNIFIED',
 'These towers have the same natural frequency. One has ten times more damping.',
 'The table shakes at their natural frequency. Look at the roof motion relative to the base.',
 'The orange tower stores more energy. Stronger damping in the green tower limits the peak and settles it faster.'),
'tower':('The tipping point','CENTRE OF MASS','RIGID BLOCK  /  NO SLIDING',
 'The white line marks the center of mass. Will the tower fall back or tip over?',
 'At ten degrees it rocks back. Now try twenty degrees. The line crosses the edge.',
 'Gravity now turns the tower outward. The tipping angle depends on the ratio of width to height.'),
'dam':('How fast is the flood?','WAVE FRONT','DRY BED  /  NO FRICTION',
 'A gate holds back one meter of water. How far will the flood travel in a second?',
 'Remove the gate. The thin front races ahead while the surface behind it slopes down.',
 'In this ideal shallow water model, the front travels about six meters in a second. Real terrain changes that speed.')}
G=9.81
def fall(kind,seconds,angle=0):
    # Semi-implicit rotation about a fixed transverse edge. Stop at first contact.
    a=radians(angle);v=0
    for _ in range(round(seconds*600)):
        acc=1.5*G*cos(a)/6 if kind=='bridge' else 1.5*G*(4*sin(a)-cos(a))/17
        v+=acc/600;a+=v/600
        if a<=0:return 0
        if a>=pi/2:return pi/2
    return a
@lru_cache(None)
def shake():
    # Base acceleration from a smooth finite displacement pulse.
    dt=1/480;w=2*pi
    time=np.arange(0,17,dt)
    base=.014*np.sin(w*time)*np.where(time<8,np.sin(pi*time/8)**2,0.)
    accel=np.gradient(np.gradient(base,dt),dt)
    rows=[base]
    for damping in (.02,.20):
        x=v=0;history=[]
        for g in accel:
            v-=dt*(2*damping*w*v+w*w*x+g);x+=dt*v;history.append(x)
        rows.append(np.array(history))
    return np.array(rows)
def water(x,t):
    if t<=0:return float(x<0)
    return min(1,max(0,(2*sqrt(G)-x/t)/(3*sqrt(G))))**2
def rot(angle):
    c=cos(angle);s=sin(angle)
    return np.array([[c,0,s],[0,1,0],[-s,0,c]])
corners=np.array([[x,y,z] for z in (-.5,.5) for y in (-.5,.5) for x in (-.5,.5)])
faces=np.array([[0,2,3,1],[4,5,7,6],[0,1,5,4],[2,6,7,3],[0,4,6,2],[1,3,7,5]])
I=np.eye(3)
mint=(74,239,203);orange=(255,157,65);light=(210,230,247);steel=(80,109,151);ink=(32,51,82);blue=(44,158,239)
@lru_cache(None)
def raster():
    lib=ct.CDLL(str(Path(__file__).with_name('depth.so')))
    fn=lib.raster;fn.argtypes=[ct.c_void_p,ct.c_void_p,ct.c_void_p,ct.c_int];fn.restype=None
    return fn
class Scene:
    def __init__(self,az,el,focus,scale):
        self.boxes=[];self.colors=[];self.focus=np.array(focus);self.scale=scale
        self.view=np.array([[cos(az),sin(az),0],[sin(az)*sin(el),-cos(az)*sin(el),-cos(el)],[sin(az)*cos(el),-cos(az)*cos(el),sin(el)]])
    def project(self,xyz):
        p=(np.asarray(xyz)-self.focus)@self.view.T
        p[...,:2]*=self.scale/(1-p[...,2:]/21)
        p[...,:2]+=[348,615]
        return p
    def box(self,center,size,col,R=I,pivot=None):
        pts=corners*size+center
        if pivot is not None:pts=(pts-pivot)@R.T+pivot
        self.boxes.append(pts);self.colors.append(col)
    def image(self):
        mesh=np.asarray(self.boxes)[:,faces]
        normals=np.cross(mesh[:,:,1]-mesh[:,:,0],mesh[:,:,2]-mesh[:,:,0])
        normals/=np.maximum(1e-10,np.linalg.norm(normals,axis=-1,keepdims=True))
        shades=.57+.43*np.maximum(0,normals@[-.35,-.46,.81])
        color=np.ascontiguousarray(np.array(self.colors)[:,None]*shades[...,None],dtype=np.uint8)
        pts=np.ascontiguousarray(self.project(mesh),dtype=np.float32)
        img=np.empty((1280,720,3),np.uint8)
        raster()(img.ctypes.data,pts.ctypes.data,color.ctypes.data,len(self.boxes)*6)
        return Image.fromarray(img)
    def deck(self,length,width,z):
        self.box((0,0,z-.16),(length,width,.3),ink)
        for x in np.arange(-length/2,length/2,.5):
            self.box((x,0,z),(.012,width,.007),steel)
        for y in np.arange(-width/2,width/2,.5):
            self.box((0,y,z),(length,.012,.007),steel)
        self.box((0,-width/2,z-.09),(length,.03,.045),mint)
@lru_cache(None)
def font(size):
    return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',size)
def draw(kind,t):
    head,metric,limit=STUDIES[kind][:3]
    az=.32+.21*sin(t*.34);el=.35+.08*cos(t*.36)
    marks=[];trace=None
    if kind=='bridge':
        tm=min(1.24,max(0,(t-5)/7));a=fall(kind,tm)
        scene=Scene(az,el,(0,0,3.5),76);scene.deck(8,4,0)
        for x in [-3.4,3.4]:
            if x>0 and t>=5:continue
            scene.box((x,0,3.25),(.68,1.85,6.5),steel)
            for h in range(1,7):scene.box((x,0,h),(.72,1.89,.06),light)
            scene.box((x,0,6.5475),(.96,2,.095),orange if x>0 else mint)
        def girder(x,y,z,l,w,h,c):scene.box((x,y,z),(l,w,h),c,rot(a),(-3,0,6.7))
        girder(0,0,6.7,6,1.5,.21,light);girder(0,0,6.82,6,1.44,.035,ink)
        for i in range(12):
            girder(-2.8+i*.5,0,6.85,.24,.04,.02,light)
            for y in (-.73,.73):girder(-2.85+i*.5,y,7,.05,.05,.34,orange)
        for y in (-.73,.73):girder(0,y,7.18,6,.055,.06,orange)
        scene.box((-3,0,6.7),(.22,2,.22),mint)
        number=f'{degrees(a):.1f}°';sub='6 m span   /   right support '+('removed' if t>=5 else 'in place')
        result='Fastest at vertical';note='Gravity converts height into motion.'
    elif kind=='quake':
        scene=Scene(az,el,(0,0,2.2),99);scene.deck(5.9,3,0)
        arr=shake();idx=min(arr.shape[1]-1,int(max(t-3,0)*480))
        base=arr[0,idx]*6
        scene.box((base,0,.16),(5.45,2.63,.28),steel)
        for j,c in enumerate((orange,mint)):
            for level in range(11):
                x=base+(-1.33 if not j else 1.33)+6*arr[j+1,idx]*level/10
                z=.36+.39*level
                scene.box((x,0,z),(1.37,1.45,.105),c)
                if level<10:
                    scene.box((x,0,z+.2),(1.24,1.3,.31),ink)
                    for col in range(4):scene.box((x-.45+col*.30,-.66,z+.2),(.19,.02,.18),light)
            marks.append(((x,0,5.02),['2%','20%'][j],c))
        peaks=np.max(abs(arr[1:,:idx+1]),axis=1)*100
        number='%.1f   /   %.1f cm'%tuple(peaks);sub='Damping ratio    2%   /   20%';trace=arr[1:,max(0,idx-2400):idx:10]
        result='Higher damping, less sway';note='Same base motion and natural frequency.'
    elif kind=='tower':
        scene=Scene(az,el,(1.5,0,2),100)
        tm=max(0,(t-(9 if t>=9 else 3))*.26)
        a=fall(kind,tm,20 if t>=9 else 10)
        R=rot(a);scene.box((1.5,0,-.18),(6.9,3.5,.35),steel)
        for i in range(10):
            z=.2+i*.4
            scene.box((-.5,0,z),(1,1,.396),ink,R,(0,0,0))
            scene.box((-.5,0,z+.14),(1.02,1.02,.055),orange,R,(0,0,0))
            for j in range(3):scene.box((-.8+.3*j,-.505,z-.04),(.19,.02,.18),light,R,(0,0,0))
        x,_,z=R@[-.5,0,2]
        scene.box((x,-.58,z/2),(.018,.02,z),light);scene.box((x,-.58,z),(.13,.13,.13),mint)
        scene.box((0,-.59,.02),(.07,.09,.1),orange)
        number='%.1f°'%degrees(a);metric='TILT FROM VERTICAL'
        sub='1 × 4 m block    /    release '+('20°' if t>=9 else '10°')
        result='Threshold   %.1f°'%degrees(atan(.25));note='The mass centre passes the pivot.'
    else:
        tm=min(1,max(0,(t-5)/9))
        scene=Scene(az,.52+.14*sin(t*.31),(1.6,0,.5),51)
        scene.box((1.6,0,-.24),(11,3.7,.47),steel)
        for y in [-1.78,1.78]:scene.box((1.6,y,.12),(11,.12,.29),light)
        for x in range(-3,8):
            scene.box((x,0,.01),(.025,3.45,.01),light)
            if x>=0 and x%2==0:marks.append(((x,-2.35,0),str(x)+'m',light))
        for j in range(172):
            x=-3.85+j*.063;h=water(x,tm)
            if h>0:scene.box((x,0,h/2+.026),(.064,3.36,h),blue if j%9 else (90,206,255))
        if t<5:scene.box((0,0,1),(.13,3.5,2),orange)
        front=2*sqrt(G)*tm;scene.box((front,0,.063),(.058,3.43,.08),mint)
        number=f'{front:.2f} m';sub='Model time   %.2f s   /   depth 1 m'%tm
        result='Front speed   6.26 m/s';note='Instant release in an ideal channel.'
    im=scene.image();d=ImageDraw.Draw(im)
    def label(x,y,s,size,col=light,maxw=600):
        while size>12 and font(size).getlength(s)>maxw:size-=1
        d.text((x,y),s,font=font(size),fill=col,anchor='mm')
    for xyz,s,c in marks:
        x,y,_=scene.project(xyz);label(x,y,s,21,c)
    label(348,115,'STEPPE     /     LAB      +      3D',23,mint)
    label(348,195,head,52,(248,250,255))
    label(348,259,limit,18)
    d.rounded_rectangle((48,942,648,1134),25,fill='#111f34',outline='#314665',width=2)
    label(348,979,metric if t<14 else 'RESULT',19,mint)
    label(348,1037,number if t<14 else result,43,(250,251,255),550)
    label(348,1098,sub if t<14 else note,22,light,550)
    if trace is not None and trace.shape[1]>1:
        for r,c in zip(trace,(orange,mint)):
            d.line([(90+2*j,863-v*250) for j,v in enumerate(r)],c,3)
    label(348,1175,'IDEALIZED SIMULATION     /     NOT DESIGN DATA',16,steel)
    d.line((56,1210,640,1210),ink,4);d.line((56,1210,56+584*t/20,1210),mint,4)
    return im
