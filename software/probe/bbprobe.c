/* A value blackbox for software/check.sh: y = (a*x1*x1 + x2) mod m, with a
 * and m taken from the blackbox_dll arguments (defaults 1 and 7).
 *
 * It uses the MiniZinc 2.11 library contract (fzn_init, fzn_clone, fzn_free,
 * fzn_blackbox with an instance pointer and 64-bit integers), so it checks
 * that a solver loads a library, calls it and uses its output. */
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>

typedef struct {
  int64_t a, m;
} probe;

void *fzn_init(const char **args, size_t n) {
  probe *p = malloc(sizeof *p);
  p->a = n > 0 ? atoll(args[0]) : 1;
  p->m = n > 1 ? atoll(args[1]) : 7;
  return p;
}

void *fzn_clone(void *p) {
  probe *q = malloc(sizeof *q);
  *q = *(probe *)p;
  return q;
}

void fzn_free(void *p) { free(p); }

void fzn_blackbox(void *v, const int64_t *in, size_t ni, const double *fi,
                  size_t nfi, int64_t *out, size_t no, double *fo, size_t nfo) {
  probe *p = v;
  (void)fi, (void)nfi, (void)fo, (void)nfo;
  if (ni != 2 || no != 1) return; /* wrong shape: leave the output alone */
  out[0] = ((p->a * in[0] * in[0] + in[1]) % p->m + p->m) % p->m;
}
