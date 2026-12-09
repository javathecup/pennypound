#import <Metal/Metal.h>
#import <Foundation/Foundation.h>
#include <chrono>
#include <cstdio>
static const char *SRC = R"(
#include <metal_stdlib>
using namespace metal;
kernel void lut(device const uint *syn [[buffer(0)]], device const ushort *tab [[buffer(1)]],
                device ulong *out [[buffer(2)]], uint i [[thread_position_in_grid]]) {
  out[i] = tab[syn[i] & 63u];
})";
int main() {
  @autoreleasepool {
    id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
    printf("device: %s | unified memory: %d | max threads/tg: %lu\n", dev.name.UTF8String,
           (int)dev.hasUnifiedMemory, (unsigned long)dev.maxThreadsPerThreadgroup.width);
    NSError *err = nil;
    auto t0 = std::chrono::steady_clock::now();
    id<MTLLibrary> lib = [dev newLibraryWithSource:@(SRC) options:nil error:&err];
    auto t1 = std::chrono::steady_clock::now();
    if (!lib) { printf("compile failed: %s\n", err.localizedDescription.UTF8String); return 1; }
    id<MTLComputePipelineState> ps = [dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"lut"] error:&err];
    id<MTLCommandQueue> q = [dev newCommandQueue];
    id<MTLBuffer> syn = [dev newBufferWithLength:4 options:MTLResourceStorageModeShared];
    id<MTLBuffer> tab = [dev newBufferWithLength:128 options:MTLResourceStorageModeShared];
    id<MTLBuffer> out = [dev newBufferWithLength:8 options:MTLResourceStorageModeShared];
    for (int s = 0; s < 64; ++s) ((uint16_t *)tab.contents)[s] = (uint16_t)(s * 3);
    const int N = 2000; double ns[N];
    for (int k = 0; k < N; ++k) {
      ((uint32_t *)syn.contents)[0] = k & 63;
      auto a = std::chrono::steady_clock::now();
      id<MTLCommandBuffer> cb = [q commandBufferWithUnretainedReferences];
      id<MTLComputeCommandEncoder> e = [cb computeCommandEncoder];
      [e setComputePipelineState:ps]; [e setBuffer:syn offset:0 atIndex:0];
      [e setBuffer:tab offset:0 atIndex:1]; [e setBuffer:out offset:0 atIndex:2];
      [e dispatchThreads:MTLSizeMake(1,1,1) threadsPerThreadgroup:MTLSizeMake(1,1,1)];
      [e endEncoding]; [cb commit]; [cb waitUntilCompleted];
      ns[k] = std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now() - a).count();
      if (((uint64_t *)out.contents)[0] != (uint64_t)((k & 63) * 3)) { printf("WRONG at %d\n", k); return 1; }
    }
    std::sort(ns + 200, ns + N);  // drop warmup
    int m = N - 200;
    printf("runtime shader compile: %.1f ms\n", std::chrono::duration<double, std::milli>(t1 - t0).count());
    printf("per-dispatch round trip (1 syndrome, %d samples): min %.1f us, p50 %.1f us, p99 %.1f us\n",
           m, ns[200] / 1e3, ns[200 + m / 2] / 1e3, ns[200 + m * 99 / 100] / 1e3);
  }
}
