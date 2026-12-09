// [[13,1,3]] hypergraph-product decoder as a Backline CoprocessorFn (native arm64).
//
// Stands in for demo 2's css_bp_decoder (Triton, ROCm/CUDA only). Exact minimum-weight
// lookup: every syndrome produced by a weight-0/1 error maps to that error, then any
// remaining syndrome reachable by weight 2 maps to the first weight-2 error found.
//
// Wire format (qp.backline.decode, bitpack=True): 8 bytes in, syndrome bit i at bit i
// (little-endian); 8 bytes out, correction bit q at bit q.
//   fn_id 0: X syndrome (Hx checks) -> Z correction
//   fn_id 1: Z syndrome (Hz checks) -> X correction
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define N 13
#define CHECKS 6

static const uint8_t HX[CHECKS][N] = {
    {1,0,0,1,0,0,0,0,0,1,0,0,0}, {0,1,0,0,1,0,0,0,0,1,1,0,0}, {0,0,1,0,0,1,0,0,0,0,1,0,0},
    {0,0,0,1,0,0,1,0,0,0,0,1,0}, {0,0,0,0,1,0,0,1,0,0,0,1,1}, {0,0,0,0,0,1,0,0,1,0,0,0,1}};
static const uint8_t HZ[CHECKS][N] = {
    {1,1,0,0,0,0,0,0,0,1,0,0,0}, {0,1,1,0,0,0,0,0,0,0,1,0,0}, {0,0,0,1,1,0,0,0,0,1,0,1,0},
    {0,0,0,0,1,1,0,0,0,0,1,0,1}, {0,0,0,0,0,0,1,1,0,0,0,1,0}, {0,0,0,0,0,0,0,1,1,0,0,0,1}};

static uint16_t LUT[2][1 << CHECKS];  // syndrome -> correction mask over 13 qubits
static int ready = 0;

static uint8_t col_syndrome(const uint8_t H[CHECKS][N], int q) {
    uint8_t s = 0;
    for (int c = 0; c < CHECKS; ++c) s |= (uint8_t)(H[c][q] << c);
    return s;
}

static void build(int id, const uint8_t H[CHECKS][N]) {
    uint8_t seen[1 << CHECKS] = {0};
    seen[0] = 1;
    uint8_t col[N];
    for (int q = 0; q < N; ++q) col[q] = col_syndrome(H, q);
    for (int q = 0; q < N; ++q)
        if (!seen[col[q]]) { seen[col[q]] = 1; LUT[id][col[q]] = (uint16_t)(1u << q); }
    for (int a = 0; a < N; ++a)
        for (int b = a + 1; b < N; ++b) {
            uint8_t s = col[a] ^ col[b];
            if (!seen[s]) { seen[s] = 1; LUT[id][s] = (uint16_t)((1u << a) | (1u << b)); }
        }
}

// ABI of Catalyst v0.16.0b1 (the installed wheel): fn(in, in_len, out, out_cap, ctx), where `in`
// is the 16-byte wire frame {u64 value; u32 decoder_id; u32 seq_num}. Catalyst main later moved
// decoder_id into its own fn_id argument; rebuild against that signature if you upgrade.
size_t hgp_decoder(const void *in, size_t in_len, void *out, size_t out_cap, void *ctx) {
    (void)ctx;
    if (!in || !out || in_len < 12 || out_cap < 8) return 0;
    uint32_t fn_id;
    memcpy(&fn_id, (const uint8_t *)in + 8, sizeof fn_id);
    if (fn_id > 1) return 0;
    if (!ready) { build(0, HX); build(1, HZ); ready = 1; }
    uint8_t syndrome = ((const uint8_t *)in)[0] & ((1u << CHECKS) - 1);
    uint64_t corr = LUT[fn_id][syndrome];
    memcpy(out, &corr, 8);  // arm64 is little-endian, matching the bitpack layout
    return 8;
}
