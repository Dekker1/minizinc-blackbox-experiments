/* Toy blackboxes for the HiGHS user propagator tests.
 *
 * fzn_init args select the mode:
 *   "prodle" K   bounds blackbox over (x, y), x, y >= 0: x * y <= K
 *   "scramble"   value blackbox: out[i] = (7 * in[i] + 3) mod 11, for each input
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
  int mode; /* 0 prodle, 1 scramble */
  int64_t k;
} inst;

void* fzn_init(const char** args, size_t n) {
  inst* s = calloc(1, sizeof(inst));
  if (n >= 1 && strcmp(args[0], "scramble") == 0) {
    s->mode = 1;
  } else {
    s->mode = 0;
    s->k = n >= 2 ? atoll(args[1]) : 30;
  }
  return s;
}
void* fzn_clone(void* p) {
  inst* s = malloc(sizeof(inst));
  memcpy(s, p, sizeof(inst));
  return s;
}
void fzn_free(void* p) { free(p); }

void fzn_blackbox(void* p, const int64_t* in, size_t in_n, const double* fin, size_t fin_n,
                  int64_t* out, size_t out_n, double* fout, size_t fout_n) {
  inst* s = p;
  (void)fin; (void)fin_n; (void)fout; (void)fout_n;
  if (s->mode == 1) {
    for (size_t i = 0; i < out_n && i < in_n; ++i) out[i] = ((7 * in[i] + 3) % 11 + 11) % 11;
    return;
  }
  /* bounds: in = [lx, ux, ly, uy] */
  int64_t lx = in[0], ux = in[1], ly = in[2], uy = in[3];
  memcpy(out, in, 4 * sizeof(int64_t));
  if (lx < 0) lx = 0;
  if (ly < 0) ly = 0;
  if (lx * ly > s->k) { /* empty */
    out[0] = 1; out[1] = 0;
    return;
  }
  if (ly > 0 && ux > s->k / ly) out[1] = s->k / ly;
  if (lx > 0 && uy > s->k / lx) out[3] = s->k / lx;
}
