#include <algorithm>
#include <cmath>
#include <vector>
using namespace std;
// Screen-space depth buffer. Reciprocal camera distance interpolates linearly.
extern "C" void raster(unsigned char* out,float* vertices,unsigned char* rgb,int count){
 constexpr int W=720,H=1280;
 vector<float> depth(W*H,0);
 for(int y=0;y<H;y++)for(int x=0;x<W;x++){
  float g=max(0.f,1.f-((x-340)*(x-340)+(y-589)*(y-589))*.0000024f);
  auto p=out+(y*W+x)*3;
  p[0]=7+15*g;p[1]=14+30*g;p[2]=27+46*g;
 }
 for(int j=0;j<count;j++){
  float *a=vertices+12*j;
  for(int k=1;k<=2;k++){
   float *b=a+3*k,*c=b+3;
   float bx=b[0]-a[0],by=b[1]-a[1],cx=c[0]-a[0],cy=c[1]-a[1];
   float det=bx*cy-by*cx;if(abs(det)<.0001f)continue;
   int x0=max(0,(int)min({a[0],b[0],c[0]})),x1=min(W-1,(int)ceil(max({a[0],b[0],c[0]})));
   int y0=max(0,(int)min({a[1],b[1],c[1]})),y1=min(H-1,(int)ceil(max({a[1],b[1],c[1]})));
   for(int y=y0;y<=y1;y++)for(int x=x0;x<=x1;x++){
    float u=((x-a[0])*cy-(y-a[1])*cx)/det,v=((y-a[1])*bx-(x-a[0])*by)/det;
    if(u<-.0001f||v<-.0001f||u+v>1.0001f)continue;
    float d=(1-u-v)/(21-a[2])+u/(21-b[2])+v/(21-c[2]);
    int pos=y*W+x;if(d<depth[pos])continue;
    depth[pos]=d;for(int i=0;i<3;i++)out[3*pos+i]=rgb[j*3+i];
   }
  }
 }
}
