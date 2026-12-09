#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <pthread.h>
#include <stdlib.h>
#include "code.h"
size_t hgp_decoder(const void*,size_t,void*,size_t,void*);
static inline uint64_t rng(uint64_t*s){uint64_t x=*s;x^=x<<13;x^=x>>7;x^=x<<17;return *s=x;}
static inline uint64_t synd(const uint64_t*H,uint64_t e){uint64_t s=0;for(int i=0;i<NC;i++)s|=(uint64_t)__builtin_parityll(H[i]&e)<<i;return s;}
typedef struct{uint64_t shots,fail,seed;uint32_t thr;}job;
static void*run(void*a){job*j=a;uint64_t s=j->seed;uint8_t in[16]={0};uint64_t out;
 for(uint64_t k=0;k<j->shots;k++){uint64_t e=0;for(int q=0;q<NQ;q++)if((uint32_t)rng(&s)<j->thr)e|=1ULL<<q;
  uint64_t sy=synd(HZ,e);uint32_t id=1;memcpy(in,&sy,8);memcpy(in+8,&id,4);hgp_decoder(in,16,&out,8,0);
  uint64_t r=e^out; j->fail+=__builtin_parityll(r&LZM);}return 0;}
int main(int c,char**v){int T=atoi(v[1]);uint64_t n=10000000ULL;double p=0.05;pthread_t t[16];job J[16];
 struct timespec a,b;clock_gettime(CLOCK_MONOTONIC,&a);
 for(int i=0;i<T;i++){J[i]=(job){n/T,0,0x9E3779B97F4A7C15ULL*(i+1),(uint32_t)(p*4294967296.0)};pthread_create(&t[i],0,run,&J[i]);}
 uint64_t f=0;for(int i=0;i<T;i++){pthread_join(t[i],0);f+=J[i].fail;}
 clock_gettime(CLOCK_MONOTONIC,&b);double s=(b.tv_sec-a.tv_sec)+(b.tv_nsec-a.tv_nsec)/1e9;
 printf("threads=%d shots=%llu p=%.2f LER=%.4g sec=%.3f Mshots/s=%.1f\n",T,n,p,(double)f/n,s,n/s/1e6);}
