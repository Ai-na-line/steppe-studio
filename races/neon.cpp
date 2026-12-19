#include <cmath>
#include <algorithm>
using namespace std;
struct V{float x,y,z;
V operator+(V b)const{return{x+b.x,y+b.y,z+b.z};}
V operator-(V b)const{return{x-b.x,y-b.y,z-b.z};}
V operator*(float s)const{return{x*s,y*s,z*s};}
float dot(V b)const{return x*b.x+y*b.y+z*b.z;}
};
float sq(float a){return a*a;}
V ice{28,194,255},pink{255,42,107},white{255,255,255},navy{6,13,40};
V colors[]={{255,29,71},{0,211,255},{255,172,7},{61,255,108}};
extern "C" void render(unsigned char*buf,float*o,int count,float cam,float ang,float yaw,float dist,int players,int theme,int finish,float bend,float center,int gaps){
if(theme==1){ice={255,105,27};pink={255,44,129};navy={42,7,36};}if(theme==2){ice={20,255,182};pink={245,211,50};navy={0,32,35};}
float ca=cos(ang),sa=sin(ang),u=cos(yaw),v=sin(yaw);
V R{u,-v,0},U{v*ca,u*ca,sa},D{v*sa,u*sa,-ca},eye=V{center,cam,0}-D*dist;
#pragma omp parallel for num_threads(2)
for(int j=0;j<1280;j++)for(int i=0;i<720;i++){
 V ray=D+R*((i-360)/1010.f)+U*((640-j)/1010.f);
 float t=-eye.z/ray.z;V p=eye+ray*t;
 float localX=p.x-bend*sin(p.y/370.0);float x=abs(localX),y=p.y,b=abs(x-290),k=y+5000;
 int m=int(k)%160;
 V c=(theme==2?V{2,68,71}:theme==1?V{84,19,64}:V{17,38,82})+ice*(.19f/(1+sq(b/50)))+V{8,14,27}*(1.f/(1+sq((localX-90)/70)));
 if(int(k)%80<2||int(x+40)%80<2)c=c+ice*.065;
 if(x>230&&x<265&&int(k+abs(x-247)*.85)%160<12)c=ice*.6;
 if(y>=finish&&y<finish+58||y>=-58&&y<0)c=(int((localX+290)/29)+int((y+58)/29))%2?white:navy;
 if(x>290)c=navy+ice*(.25f/(1+sq((x-300)/30)))+pink*(.33f/(1+sq((x-355)/12)));
 if(x>331&&x<346&&m<130)c=V{36,53,97};
 if(x>350&&x<354)c=pink;
 float side=localX<0?-1:1;
 float tt=(38-eye.z)/ray.z;V top=eye+ray*tt;top.x-=bend*sin(top.y/370.0);
 if(abs(top.x)>290&&abs(top.x)<327){
 t=tt;float a=abs(top.x)-290;
 c=a<5?white:a<10?ice:a>33?ice*.6:(int(top.y+5000)%130<101?V{59,86,153}:navy);
 if(a>13&&a<30&&int(top.y+5000)%260<117)c=pink;
 }else if(x>290&&abs(top.x)<=290){
 t=tt;float z=top.z;c=z>29||z<5?ice:V{10,32,84};
 }
 if(gaps>0.5 && y>0.0 && y<float(finish) && x<290.0){
 float ramp=y-1370.0-2450.0*floor((y-1370.0)/2450.0);
 if(ramp<100.0)c=(int(ramp+x*.42)%34<12?white:ice*.55);
 else if(ramp<405.0)c=(ramp<112.0||ramp>393.0)?pink:navy*.25;
 }

 for(int l=0;l<count;l++){
 float *a=o+l*4;float dx=p.x-a[0],dy=p.y-a[1],r=a[2];bool ball=l<players;
 if(abs(dx)>165||abs(dy)>230)continue;
 V col=ball?colors[l]:(a[3]?pink:ice);
 float dd=sq(dx)+sq(dy),rr=r*r;
 if(x<290){
 c=c+col*((ball?.6f:.29f)/(1+dd/(rr*1.9f)));
 if(ball&&dy<0)c=c+col*(.52f*max(0.f,1+dy/225)/(1+sq(dx/16)));
 if(dd<rr*2)c=c*(.36f+.32f*dd/rr);
 float f=(eye.z+30)/(-ray.z);
 if(sq(eye.x+ray.x*f-a[0])+sq(eye.y+ray.y*f-a[1])<rr)c=c+col*.32;
 }
 }
 for(int l=0;l<count;l++){
 float *a=o+l*4;float r=a[2];if(abs(p.x-a[0])>200||abs(p.y-a[1])>430)continue;
 V q=eye-V{a[0],a[1],30.f+(l<players?a[3]:0.f)};
 if(l<players){
 float B=q.dot(ray),A=ray.dot(ray),H=B*B-A*(q.dot(q)-r*r);if(H<=0)continue;
 float f=(-B-sqrt(H))/A;if(f>=t)continue;t=f;
 V n=(q+ray*t)*(1/r);float h=n.dot(U),w=n.dot(R),z=-n.dot(D);
 V col=colors[l];float light=max(0.f,.65f*h-.48f*w+.55f*z);
 c=col*(.38+.75*light)+white*(.32*sq(light*light)+.62*sq(1-z));
 if(sq(w/.87)+sq((h+.075)/.59)<1){
 c=navy+ice*(.15*max(0.f,h+.3f));
 float e=sq((abs(w)-.31)/.106)+sq((h+.06)/.275);
 c=c+col*(.8/(1+e));if(e<1)c=white;
 }
 if(sq((w+.34)/.39)+sq((h-.63)/.09)<1||abs(w)>.87&&h>-.26)c=c+white*.7;
 }else{
 V col=a[3]?pink:ice;
 float f=(62-eye.z)/ray.z;
 float rad=sqrt(sq(q.x+ray.x*f)+sq(q.y+ray.y*f))/r;
 if(rad<1&&f<t){
 t=f;c=rad>.94?white:rad>.82?col:rad>.74?navy:V{36,68,127}+col*.22;
 float a1=abs(q.x+ray.x*f)/r,b1=(q.y+ray.y*f)/r;
 if(abs(b1+a1-.23)<.10&&a1<.41||abs(b1+a1+.09)<.09&&a1<.41)c=white;
 }else{
 float B=q.x*ray.x+q.y*ray.y,A=sq(ray.x)+sq(ray.y),H=B*B-A*(sq(q.x)+sq(q.y)-r*r);if(H<=0)continue;
 f=(-B-sqrt(H))/A;float z=eye.z+f*ray.z;if(z<0||z>62||f>=t)continue;t=f;
 float s=(q.x+f*ray.x)/r;
 c=(z<8||abs(z-33)<4||z>54?col:V{17,40,91})*(.55+.52*abs(s))+white*(.38/(1+sq((s+.58)*10)));
 }}
 }
 float fog=clamp((y-cam-480)/1500,0.f,.78f);c=c*(1-fog)+V{24,57,110}*fog;
 auto bfr=buf+3*(j*720+i);for(float h:{c.x,c.y,c.z})*bfr++=min(255.f,max(0.f,h));
}}
