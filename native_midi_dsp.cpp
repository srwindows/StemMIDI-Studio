#include <atomic>
#include <algorithm>
#include <cmath>
#include <vector>
#include <array>
#include <chrono>
#include <cstdint>
#include <thread>
using namespace std;
static float lin(float db){return powf(10,db*.05f);}
static float db(float a){return 20*log10f(max(a,1e-8f));}
static float coef(float rate,float t){return expf(-1/(rate*t));}
struct Delay {
 vector<float> v; unsigned p=0; float lp=0;
 Delay()=default; void init(int n){v.assign(max(2,n),0);p=0;lp=0;}
 float comb(float x,float fb){float y=v[p];lp=.68f*lp+.32f*y;v[p]=x+fb*lp;p=(p+1)%v.size();return y;}
 float all(float x){float y=v[p];float o=y-.55f*x;v[p]=x+.55f*y;p=(p+1)%v.size();return o;}
};
struct DSP {
 float rate; atomic<float> v[11]; atomic<float> cr{0},lr{0}; float low[2]{},high[2]{},rms=0,cg=1,lg=1;
 Delay combs[2][8],ap[2][4]; vector<float> ch[2]; unsigned pos=0; double phase=0;
 DSP(float r):rate(r){float defaults[]={18,0,0,0,0,0,0,-1,1,1,0};for(int i=0;i<11;i++)v[i]=defaults[i];
 int lengths[]={1557,1617,1491,1422,1277,1356,1188,1116}, alls[]={225,341,441,556};
 for(int c=0;c<2;c++){ch[c].assign(int(r*.06)+4,0);for(int i=0;i<8;i++)combs[c][i].init(int((lengths[i]+c*37)*r/44100));for(int i=0;i<4;i++)ap[c][i].init(int((alls[i]+c*23)*r/44100));}}
 void config(const float* a){for(int i=0;i<11;i++)v[i].store(a[i],memory_order_relaxed);}
 void process(float* out,unsigned long n){
 float a[11];for(int i=0;i<11;i++)a[i]=v[i].load(memory_order_relaxed);
 float g=lin(a[0])*a[8]*a[9],b=lin(a[1]),m=lin(a[2]),t=lin(a[3]),comp=a[4]*.01f,rev=a[5]*.0075f,chor=a[6]*.005f,ceil=lin(a[7]);
 float ratio=1+5*comp,threshold=-20,makeup=lin(comp*9*(1-1/ratio)),attack=coef(rate,.012),release=coef(rate,.15),det=coef(rate,.008),limrel=coef(rate,.085);
 float lo=1-coef(rate,1/(2*3.14159265f*260)),hi=1-coef(rate,1/(2*3.14159265f*3200)),fb[2][8];
 for(int c=0;c<2;c++)for(int j=0;j<8;j++)fb[c][j]=powf(.001f,float(combs[c][j].v.size())/(rate*2.4f));
 float maxcr=0,maxlr=0;for(unsigned long i=0;i<n;i++){
 float x[2]={out[2*i]*g*min(1.f,1-a[10]),out[2*i+1]*g*min(1.f,1+a[10])};
 for(int c=0;c<2;c++){low[c]+=lo*(x[c]-low[c]);high[c]+=hi*(x[c]-high[c]);x[c]=low[c]*b+(high[c]-low[c])*m+(x[c]-high[c])*t;}
 if(comp>0){rms=det*rms+(1-det)*(x[0]*x[0]+x[1]*x[1])*.5f;float over=db(sqrtf(rms))-threshold;float knee=over<-3?0:over>3?over:(over+3)*(over+3)/12;
 float want=lin(-knee*(1-1/ratio));float k=want<cg?attack:release;cg=k*cg+(1-k)*want;maxcr=max(maxcr,-db(cg));for(float &s:x)s*=cg*makeup;}else{cg=1;rms=0;}
 if(chor>0){float wet[2]{};for(int c=0;c<2;c++){ch[c][pos]=x[c];for(int j=0;j<3;j++){float delay=(.014f+.006f*j+.0016f*sinf(phase*(1+.17f*j)+j*2.094f+c*1.1f))*rate;float at=pos-delay;if(at<0)at+=ch[c].size();int p=int(at);float f=at-p;wet[c]+=(ch[(c+j)%2][p]*(1-f)+ch[(c+j)%2][(p+1)%ch[c].size()]*f)/3;}}for(int c=0;c<2;c++)x[c]=x[c]*(1-chor*.4f)+wet[c]*chor;pos=(pos+1)%ch[0].size();phase+=2*3.14159265*.36/rate;if(phase>10000)phase=0;}
 if(rev>0){float inp=(x[0]+x[1])*.5f;for(int c=0;c<2;c++){float wet=0;for(int j=0;j<8;j++)wet+=combs[c][j].comb(inp*.19f,fb[c][j]);for(int j=0;j<4;j++)wet=ap[c][j].all(wet);x[c]=x[c]*(1-rev*.25f)+wet*rev*.75f;}}
 float peak=max(abs(x[0]),abs(x[1]));float want=min(1.f,ceil/max(peak,1e-8f));lg=want<lg?want:limrel*lg+(1-limrel)*want;maxlr=max(maxlr,-db(lg));out[2*i]=x[0]*lg;out[2*i+1]=x[1]*lg;
 }cr.store(maxcr);lr.store(maxlr);
 }
};
using F2=int(*)(void*,int,int);using F3=int(*)(void*,int,int,int);using Render=int(*)(void*,int,void*,int,int,void*,int,int);
struct Event{int type,ch,a,b;double stamp;};
static double now(){return chrono::duration<double>(chrono::steady_clock::now().time_since_epoch()).count();}
struct Engine{
 DSP dsp;void* synth;Render render;F3 on,cc,key;F2 off,pitch,pressure;int channel=0;
 array<Event,8192> q;atomic<unsigned> rd{0},wr{0};atomic_flag producer=ATOMIC_FLAG_INIT;atomic<unsigned long long> frames{0},underruns{0},drops{0};atomic<float> levels[4],track_levels[4],mix_volume{1},mix_pan{0},mix_master{1};atomic<bool> post_mix{false};atomic<float> delay{0},maxdelay{0},runtime{0};unsigned held[16][128]{},notes[128]{};
 Engine(float r,void*s,void** f,int c):dsp(r),synth(s),render((Render)f[0]),on((F3)f[1]),off((F2)f[2]),cc((F3)f[3]),pitch((F2)f[4]),pressure((F2)f[5]),key((F3)f[6]),channel(c){for(auto &x:levels)x=0;for(auto &x:track_levels)x=0;}
 void push(int t,int c,int a,int b){while(producer.test_and_set(memory_order_acquire))this_thread::yield();unsigned w=wr.load(memory_order_relaxed);if(w-rd.load(memory_order_acquire)>=q.size()){drops++;}else{q[w%q.size()]={t,c,a,b,now()};wr.store(w+1,memory_order_release);}producer.clear(memory_order_release);}
 void dispatch(Event e){int c=channel,a=e.a,b=e.b,src=e.ch;
 if(e.type==1&&b){if(!held[src][a]++){if(!notes[a]++)on(synth,c,a,b);}}else if(e.type==2||e.type==1){if(held[src][a]){if(!--held[src][a]&&notes[a]&&!--notes[a])off(synth,c,a);}}
 else if(e.type==3){if(a==120||a==123){for(auto &s:held)for(auto &x:s)x=0;for(auto &x:notes)x=0;}cc(synth,c,a,b);}
 else if(e.type==4)pitch(synth,c,a);else if(e.type==5&&pressure)pressure(synth,c,a);else if(e.type==6&&key)key(synth,c,a,b);}
 int audio(float*out,unsigned long n,unsigned long flags){double start=now();if(flags&4)underruns++;unsigned r=rd.load(memory_order_relaxed),w=wr.load(memory_order_acquire);
 for(int i=0;r!=w&&i<512;i++,r++){Event e=q[r%q.size()];float d=start-e.stamp;delay=d;maxdelay=max(maxdelay.load(),d);dispatch(e);}rd.store(r,memory_order_release);
 render(synth,(int)n,out,0,2,out,1,2);dsp.process(out,n);float s[2]{},p[2]{};
 if(post_mix.load(memory_order_acquire)){float vol=mix_volume.load(),pan=mix_pan.load(),master=mix_master.load(),g[2]={vol*min(1.f,1-pan),vol*min(1.f,1+pan)},ts[2]{},tp[2]{};for(unsigned long i=0;i<n;i++)for(int c=0;c<2;c++){float x=out[i*2+c]*g[c];ts[c]+=x*x;tp[c]=max(tp[c],abs(x));out[i*2+c]=x*master;}for(int c=0;c<2;c++){track_levels[c]=sqrtf(ts[c]/max(1UL,n));track_levels[c+2]=tp[c];}}for(unsigned long i=0;i<n;i++)for(int c=0;c<2;c++){float x=out[2*i+c];s[c]+=x*x;p[c]=max(p[c],abs(x));}
 for(int c=0;c<2;c++){levels[c]=max(sqrtf(s[c]/max(1UL,n)),levels[c].load()*.8f);levels[c+2]=max(p[c],levels[c+2].load()*.85f);}frames+=n;runtime=max(runtime.load(),float(now()-start));return 0;}
};
extern "C" {
void* stem_dsp_create(float r){return new DSP(r);} void stem_dsp_destroy(DSP*d){delete d;} void stem_dsp_config(DSP*d,const float*a){d->config(a);} void stem_dsp_process(DSP*d,float*out,unsigned long n){d->process(out,n);}
void stem_dsp_gr(DSP*d,float*out){out[0]=d->cr;out[1]=d->lr;}
void* stem_engine_create(float r,void*s,void**f,int c){return new Engine(r,s,f,c);}void stem_engine_destroy(Engine*e){delete e;}void stem_engine_config(Engine*e,const float*a){e->dsp.config(a);}void stem_engine_send(Engine*e,int t,int c,int a,int b){e->push(t,c,a,b);}
int stem_callback(const void*,void*out,unsigned long n,const void*,unsigned long flags,void*user){return ((Engine*)user)->audio((float*)out,n,flags);}
void stem_engine_mix(Engine*e,float volume,float pan,float master){e->mix_volume=volume;e->mix_pan=pan;e->mix_master=master;e->post_mix.store(true,memory_order_release);}
void stem_engine_track_levels(Engine*e,double*out){for(int i=0;i<4;i++)out[i]=e->track_levels[i];}
void stem_engine_stats(Engine*e,double*out){for(int i=0;i<4;i++)out[i]=e->levels[i];out[4]=e->frames;out[5]=e->underruns;out[6]=e->drops;out[7]=e->delay;out[8]=e->maxdelay;out[9]=e->runtime;out[10]=e->dsp.cr;out[11]=e->dsp.lr;}
void stem_sleep_ms(int ms){this_thread::sleep_for(chrono::milliseconds(ms));}
}
