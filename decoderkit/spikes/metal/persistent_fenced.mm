#import <Metal/Metal.h>
#import <Foundation/Foundation.h>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <algorithm>
static const char *SRC = R"(
#include <metal_stdlib>
using namespace metal;
// ctl[0]=req_seq ctl[1]=syndrome ctl[2]=reply_seq ctl[3]=reply ctl[4]=status ctl[5]=served
kernel void serve(coherent(device) device atomic_uint *ctl [[buffer(0)]], device const ushort *tab [[buffer(1)]],
                  constant uint &n [[buffer(2)]], constant uint &cap [[buffer(3)]]) {
  for (uint r = 0; r < n; ++r) {
    uint expect = r + 1, spins = 0;
    while (atomic_load_explicit(&ctl[0], memory_order_relaxed) != expect) {
      atomic_thread_fence(mem_flags::mem_device, memory_order_seq_cst, thread_scope_device);
      if (++spins > cap) { atomic_store_explicit(&ctl[4], 1u, memory_order_relaxed); return; }
    }
    uint s = atomic_load_explicit(&ctl[1], memory_order_relaxed);
    atomic_store_explicit(&ctl[3], (uint)tab[s & 63u], memory_order_relaxed);
    atomic_store_explicit(&ctl[5], expect, memory_order_relaxed);
    atomic_thread_fence(mem_flags::mem_device, memory_order_seq_cst, thread_scope_device);
    atomic_store_explicit(&ctl[2], expect, memory_order_relaxed);
    atomic_thread_fence(mem_flags::mem_device, memory_order_seq_cst, thread_scope_device);
  }
})";
int main(int argc, char **argv) {
  @autoreleasepool {
    uint32_t N = argc > 1 ? atoi(argv[1]) : 20000, CAP = 20000000;
    id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
    NSError *err = nil;
    id<MTLLibrary> lib = [dev newLibraryWithSource:@(SRC) options:({ MTLCompileOptions *o = [MTLCompileOptions new]; o.languageVersion = MTLLanguageVersion3_2; o; }) error:&err];
    if (!lib) { printf("compile failed: %s\n", err.localizedDescription.UTF8String); return 1; }
    id<MTLComputePipelineState> ps = [dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"serve"] error:&err];
    id<MTLCommandQueue> q = [dev newCommandQueue];
    id<MTLBuffer> ctl = [dev newBufferWithLength:64 options:MTLResourceStorageModeShared];
    id<MTLBuffer> tab = [dev newBufferWithLength:128 options:MTLResourceStorageModeShared];
    memset(ctl.contents, 0, 64);
    for (int s = 0; s < 64; ++s) ((uint16_t *)tab.contents)[s] = (uint16_t)(s * 3 + 1);
    auto *c = (std::atomic<uint32_t> *)ctl.contents;
    id<MTLCommandBuffer> cb = [q commandBuffer];
    id<MTLComputeCommandEncoder> e = [cb computeCommandEncoder];
    [e setComputePipelineState:ps]; [e setBuffer:ctl offset:0 atIndex:0]; [e setBuffer:tab offset:0 atIndex:1];
    [e setBytes:&N length:4 atIndex:2]; [e setBytes:&CAP length:4 atIndex:3];
    [e dispatchThreads:MTLSizeMake(1,1,1) threadsPerThreadgroup:MTLSizeMake(1,1,1)];
    [e endEncoding]; [cb commit];
    auto *ns = new double[N]; uint32_t ok = 0;
    auto start = std::chrono::steady_clock::now();
    for (uint32_t r = 0; r < N; ++r) {
      uint32_t syn = (r * 7) & 63;
      auto a = std::chrono::steady_clock::now();
      c[1].store(syn, std::memory_order_relaxed);
      c[0].store(r + 1, std::memory_order_release);
      while (c[2].load(std::memory_order_acquire) != r + 1) {
        if (std::chrono::steady_clock::now() - a > std::chrono::milliseconds(3000)) {
          printf("TIMEOUT at round %u (status=%u served=%u)\n", r, c[4].load(), c[5].load());
          [cb waitUntilCompleted]; printf("after wait: status=%u served=%u reply_seq=%u | cmd status=%ld error=%s\n", c[4].load(), c[5].load(), c[2].load(), (long)cb.status,
              cb.error ? cb.error.localizedDescription.UTF8String : "none"); return 1;
        }
      }
      ns[r] = std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now() - a).count();
      ok += c[3].load(std::memory_order_relaxed) == syn * 3 + 1;
    }
    double total_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
    [cb waitUntilCompleted];
    std::sort(ns + 100, ns + N); uint32_t m = N - 100;
    printf("persistent kernel: %u rounds in %.1f ms, correct %u/%u, cmd status=%ld err=%s\n", N, total_ms, ok, N,
           (long)cb.status, cb.error ? cb.error.localizedDescription.UTF8String : "none");
    printf("round trip CPU->GPU->CPU: min %.0f ns, p50 %.0f ns, p99 %.0f ns, max %.0f ns\n",
           ns[100], ns[100 + m / 2], ns[100 + m * 99 / 100], ns[N - 1]);
  }
}
