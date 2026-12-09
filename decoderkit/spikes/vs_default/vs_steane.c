// Compare upstream's precompiled Steane decoder (libsteane_coprocessor_cpu.dylib) with
// (a) a minimum-weight brute-force decoder for [[7,1,3]] (the best any decoder can do for
//     i.i.d. noise at small p), and (b) our hgp13 decoder, on: exhaustive correctness,
//     logical error rate under code-capacity noise, and per-call latency.
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "code.h"   /* hgp13: NQ, NC, HZ, LZM */
typedef size_t (*fn_t)(const void*, size_t, void*, size_t, void*);
/* Steane checks derived from SteaneLut's table {-1,6,4,5,0,3,1,2} (check 0 = MSB); qubit k <-> bit (6-k). */
static const uint8_t SH[3] = {0x78, 0x36, 0x1B};
/* Steane logical Z = all 7 qubits (any weight-3 rep is equivalent mod stabilizers). */
static int steane_syn(uint8_t e){int s=0;for(int i=0;i<3;i++)s=(s<<1)|__builtin_parity(SH[i]&e);return s;}
static uint8_t mw_table[8];
static void build_mw(void){for(int s=0;s<8;s++){int best=99;for(int e=0;e<128;e++)if(steane_syn(e)==s&&__builtin_popcount(e)<best){best=__builtin_popcount(e);mw_table[s]=e;}}}
static inline uint64_t rng(uint64_t*s){uint64_t x=*s;x^=x<<13;x^=x>>7;x^=x<<17;return *s=x;}
static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
static uint8_t steane_call(fn_t f,uint8_t e){uint8_t in[16]={0};int s=steane_syn(e);for(int i=0;i<3;i++)in[i]=(s>>(2-i))&1;
  int64_t q;if(f(in,16,&q,8,0)!=8){fprintf(stderr,"steane call failed\n");exit(1);}return q<0?0:(uint8_t)(1u<<(6-q));}
int main(int argc,char**argv){
  void*hs=dlopen(argv[1],RTLD_NOW),*hh=dlopen(argv[2],RTLD_NOW);
  fn_t steane=(fn_t)dlsym(hs,"steane_coprocessor"),hgp=(fn_t)dlsym(hh,"hgp_decoder");
  if(!steane||!hgp){fprintf(stderr,"dlsym failed\n");return 1;}
  build_mw();
  /* bit order: qubit k <-> bit (6-k), matching SteaneLut's column order; validate exhaustively */
  int ok=0;for(int q=0;q<7;q++){uint8_t e=1u<<(6-q);if(steane_call(steane,e)==e)ok++;}
  int agree=0;for(int s=0;s<8;s++){uint8_t e=mw_table[s];if(steane_call(steane,e)==mw_table[steane_syn(e)])agree++;}
  printf("steane default: corrects %d/7 single-qubit errors; agrees with min-weight on %d/8 syndromes\n",ok,agree);
  double ps[]={0.001,0.01,0.05,0.1};uint64_t N=20000000;
  for(int k=0;k<4;k++){double p=ps[k];uint32_t thr=(uint32_t)(p*4294967296.0);uint64_t s=12345,fd=0,fm=0,fh=0;
    for(uint64_t n=0;n<N;n++){uint8_t e=0;for(int q=0;q<7;q++)if((uint32_t)rng(&s)<thr)e|=1u<<q;
      uint8_t rd=e^steane_call(steane,e),rm=e^mw_table[steane_syn(e)];
      /* failure = residual not in the stabilizer group: nonzero syndrome OR odd overlap with logical Z (all ones) */
      fd+=steane_syn(rd)!=0||__builtin_parity(rd&0x7F); fm+=steane_syn(rm)!=0||__builtin_parity(rm&0x7F);}
    s=999;uint8_t in[16]={0};uint32_t id=1;uint64_t out;
    for(uint64_t n=0;n<N;n++){uint64_t e=0;for(int q=0;q<NQ;q++)if((uint32_t)rng(&s)<thr)e|=1ULL<<q;
      uint64_t sy=0;for(int i=0;i<NC;i++)sy|=(uint64_t)__builtin_parityll(HZ[i]&e)<<i;
      memcpy(in,&sy,8);memcpy(in+8,&id,4);hgp(in,16,&out,8,0);uint64_t r=e^out,rs=0;
      for(int i=0;i<NC;i++)rs|=(uint64_t)__builtin_parityll(HZ[i]&r)<<i; fh+=rs!=0||__builtin_parityll(r&LZM);}
    printf("p=%-6g  LER steane-default=%.3e  steane-min-weight=%.3e  hgp13-ours=%.3e  (%llu shots each)\n",
      p,(double)fd/N,(double)fm/N,(double)fh/N,(unsigned long long)N);}
  /* per-call latency, warm, 1e7 calls on a fixed rotating syndrome set */
  uint8_t fr[8][16]={{0}};for(int s=0;s<8;s++)for(int i=0;i<3;i++)fr[s][i]=(s>>(2-i))&1;
  int64_t q;volatile int64_t sink=0;double t=now();for(int n=0;n<10000000;n++){steane(fr[n&7],16,&q,8,0);sink+=q;}
  double ts=(now()-t)/1e7*1e9;
  uint8_t hf[64][16]={{0}};for(int s=0;s<64;s++){uint64_t v=s;uint32_t id=s&1;memcpy(hf[s],&v,8);memcpy(hf[s]+8,&id,4);}
  uint64_t o;t=now();for(int n=0;n<10000000;n++){hgp(hf[n&63],16,&o,8,0);sink+=o;}
  double th=(now()-t)/1e7*1e9;
  printf("per-call (in-process, warm): steane-default %.2f ns, hgp13 %.2f ns\n",ts,th);
  return 0;}
