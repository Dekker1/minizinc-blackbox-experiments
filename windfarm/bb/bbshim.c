/*
 * bbshim -- a blackbox_dll library that forwards to a long-lived subprocess.
 *
 * Why this exists: in exec mode Gecode spawns a *fresh* process for every
 * propagation (measured: ~70 calls/s, i.e. ~14 ms of process startup per call,
 * against ~61000 calls/s for Chuffed which keeps one process). DLL mode is
 * persistent on both solvers, so we get an interpreted blackbox at full speed
 * by wrapping the subprocess ourselves.
 *
 * It speaks exactly the documented exec-mode wire protocol, so the same
 * blackbox program works unchanged under ::blackbox_exec and under this shim.
 *
 *   build: cc -O2 -shared -fPIC -o libbbshim.so bbshim.c        (Linux)
 *          cc -O2 -dynamiclib  -o libbbshim.dylib bbshim.c      (macOS)
 *
 *   use:   ::blackbox_dll("bbshim", ["python3", "bb/windfarm.py", "instance.json"])
 *
 * The annotation's argument list is the child's argv: args[0] is the program,
 * the rest are its arguments.
 */

#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

typedef struct {
  char **argv; /* NULL-terminated copy, so fzn_clone can respawn */
  pid_t pid;
  FILE *to_child;
  FILE *from_child;
} Instance;

static void die(const char *fmt, ...) {
  va_list ap;
  va_start(ap, fmt);
  fputs("bbshim: ", stderr);
  vfprintf(stderr, fmt, ap);
  fputc('\n', stderr);
  va_end(ap);
  /* A wrong answer is worse than no answer: never let the solver continue with
   * a half-parsed response. */
  exit(1);
}

static char **copy_argv(const char **args, size_t n) {
  char **out = calloc(n + 1, sizeof *out);
  if (!out) die("out of memory");
  for (size_t i = 0; i < n; ++i) {
    out[i] = strdup(args[i]);
    if (!out[i]) die("out of memory");
  }
  return out;
}

static Instance *spawn(char **argv) {
  int in_pipe[2], out_pipe[2]; /* in: parent->child, out: child->parent */
  if (pipe(in_pipe) || pipe(out_pipe)) die("pipe: %s", strerror(errno));

  pid_t pid = fork();
  if (pid < 0) die("fork: %s", strerror(errno));

  if (pid == 0) {
    dup2(in_pipe[0], STDIN_FILENO);
    dup2(out_pipe[1], STDOUT_FILENO);
    close(in_pipe[0]); close(in_pipe[1]);
    close(out_pipe[0]); close(out_pipe[1]);
    execvp(argv[0], argv);
    fprintf(stderr, "bbshim: exec %s: %s\n", argv[0], strerror(errno));
    _exit(127);
  }

  close(in_pipe[0]);
  close(out_pipe[1]);

  Instance *inst = calloc(1, sizeof *inst);
  if (!inst) die("out of memory");
  inst->argv = argv;
  inst->pid = pid;
  inst->to_child = fdopen(in_pipe[1], "w");
  inst->from_child = fdopen(out_pipe[0], "r");
  if (!inst->to_child || !inst->from_child) die("fdopen: %s", strerror(errno));
  return inst;
}

void *fzn_init(const char **args, size_t args_size) {
  if (args_size == 0) die("needs the child argv in the annotation, e.g. "
                          "::blackbox_dll(\"bbshim\", [\"python3\", \"bb.py\"])");
  return spawn(copy_argv(args, args_size));
}

void *fzn_clone(void *instance) {
  Instance *src = instance;
  size_t n = 0;
  while (src->argv[n]) ++n;
  return spawn(copy_argv((const char **)src->argv, n));
}

void fzn_free(void *instance) {
  Instance *inst = instance;
  if (!inst) return;
  if (inst->to_child) fclose(inst->to_child); /* EOF tells the child to exit */
  if (inst->from_child) fclose(inst->from_child);
  waitpid(inst->pid, NULL, 0);
  for (size_t i = 0; inst->argv[i]; ++i) free(inst->argv[i]);
  free(inst->argv);
  free(inst);
}

/* Parse up to `n` comma-separated values from `seg` into the output array.
 * Errors out unless exactly `n` were present -- a short response silently
 * leaving stale values in the output array would corrupt the search. */
static void parse_ints(char *seg, int64_t *out, size_t n, const char *what) {
  size_t i = 0;
  for (char *tok = strtok(seg, ","); tok; tok = strtok(NULL, ",")) {
    if (!*tok || *tok == '\n') continue;
    if (i >= n) die("too many %s values in response (expected %zu)", what, n);
    errno = 0;
    char *end;
    long long v = strtoll(tok, &end, 10);
    if (errno || end == tok) die("bad %s value '%s'", what, tok);
    out[i++] = (int64_t)v;
  }
  if (i != n) die("expected %zu %s values, got %zu", n, what, i);
}

static void parse_floats(char *seg, double *out, size_t n, const char *what) {
  size_t i = 0;
  for (char *tok = strtok(seg, ","); tok; tok = strtok(NULL, ",")) {
    if (!*tok || *tok == '\n') continue;
    if (i >= n) die("too many %s values in response (expected %zu)", what, n);
    errno = 0;
    char *end;
    double v = strtod(tok, &end);
    if (errno || end == tok) die("bad %s value '%s'", what, tok);
    out[i++] = v;
  }
  if (i != n) die("expected %zu %s values, got %zu", n, what, i);
}

void fzn_blackbox(void *instance, const int64_t *int_in, size_t int_in_size,
                  const double *float_in, size_t float_in_size, int64_t *int_out,
                  size_t int_out_size, double *float_out, size_t float_out_size) {
  Instance *inst = instance;

  for (size_t i = 0; i < int_in_size; ++i)
    fprintf(inst->to_child, "%s%lld", i ? "," : "", (long long)int_in[i]);
  fputc(';', inst->to_child);
  for (size_t i = 0; i < float_in_size; ++i)
    fprintf(inst->to_child, "%s%.17g", i ? "," : "", float_in[i]);
  fputc('\n', inst->to_child);
  if (fflush(inst->to_child)) die("child closed its input: %s", strerror(errno));

  static char *line = NULL;
  static size_t cap = 0;
  if (getline(&line, &cap, inst->from_child) < 0)
    die("no response from child (did it crash?)");

  char *semi = strchr(line, ';');
  if (!semi) die("malformed response, no ';': %s", line);
  *semi = '\0';
  parse_ints(line, int_out, int_out_size, "int");
  parse_floats(semi + 1, float_out, float_out_size, "float");
}
