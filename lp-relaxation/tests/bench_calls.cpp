// Time per propagator call: cold against warm start, fresh against reused
// HiGHS object, on the inputs a search would produce.
//
// Usage: bench_calls ARGS_FILE INCUMBENT [CALLS]
//   ARGS_FILE holds the eleven fzn_init arguments, one per line (written by
//   tests/make_args.py); the options line is replaced per mode.
//
// The input boxes come from random dives with the warm propagator: from the
// root, call, apply the output, fix a random free column to a random value,
// repeat; restart at the root after a failure. lb(z) (ub(z) when minimising)
// is the incumbent, as after branch and bound found it. Every mode then runs
// on the same list of boxes, which also checks that the fresh and reused
// solvers agree exactly and counts where cold and warm outputs differ (both
// are valid; a degenerate LP has several optimal duals).
#include "lp_core.hpp"

#include <fstream>
#include <iostream>
#include <random>

using lpbb::i64;

static std::vector<std::string> read_args(const char* path) {
  std::ifstream in(path);
  std::vector<std::string> lines;
  std::string line;
  while (std::getline(in, line)) lines.push_back(line);
  if (lines.size() == 10) lines.push_back("");  // a missing options line
  return lines;
}

static std::shared_ptr<lpbb::Data> make(std::vector<std::string> a, const std::string& options) {
  a[10] = options;
  std::vector<const char*> p;
  for (auto& s : a) p.push_back(s.c_str());
  return lpbb::parse_data(p.data(), p.size());
}

int main(int argc, char** argv) {
  if (argc < 3) {
    std::cerr << "usage: bench_calls ARGS_FILE INCUMBENT [CALLS]\n";
    return 2;
  }
  auto args = read_args(argv[1]);
  const i64 incumbent = std::atoll(argv[2]);
  const int calls = argc > 3 ? std::atoi(argv[3]) : 2000;
  auto warm = make(args, "rcf,warm");
  const int n = warm->n;
  i64 zmin = 0, zmax = 0;
  for (int j = 0; j < n; ++j) {
    i64 a = warm->c[j] * warm->root_lb[j], b = warm->c[j] * warm->root_ub[j];
    zmin += std::min(a, b);
    zmax += std::max(a, b);
  }
  // Root input in model terms ([lb z, ub z, lb x1, ub x1, ...]).
  std::vector<i64> root(2 * (n + 1));
  if (warm->maximise) { root[0] = incumbent; root[1] = zmax; }
  else { root[0] = -zmax; root[1] = incumbent; }
  for (int j = 0; j < n; ++j) { root[2 + 2 * j] = warm->root_lb[j]; root[3 + 2 * j] = warm->root_ub[j]; }

  // Collect boxes.
  std::mt19937_64 rng(7);
  std::vector<std::vector<i64>> boxes;
  {
    lpbb::Solver s(warm);
    std::vector<i64> cur = root, out(cur.size());
    int depth = 0;
    long long dives = 1;
    while (static_cast<int>(boxes.size()) < calls) {
      boxes.push_back(cur);
      lpbb::propagate(s, blackbox::Input(cur.data(), cur.size()),
                      blackbox::Output(out.data(), out.size()));
      bool failed = false;
      for (std::size_t k = 0; k < out.size(); k += 2) failed |= out[k] > out[k + 1];
      std::vector<int> free_cols;
      for (int j = 0; j < n && !failed; ++j)
        if (out[2 + 2 * j] < out[3 + 2 * j]) free_cols.push_back(j);
      if (failed || free_cols.empty()) { cur = root; depth = 0; ++dives; continue; }
      cur = out;
      int j = free_cols[std::uniform_int_distribution<std::size_t>(0, free_cols.size() - 1)(rng)];
      i64 v = std::uniform_int_distribution<i64>(cur[2 + 2 * j], cur[3 + 2 * j])(rng);
      cur[2 + 2 * j] = cur[3 + 2 * j] = v;
      ++depth;
    }
    std::printf("columns=%d rows=%d boxes=%zu dives=%lld\n", n, warm->m, boxes.size(), dives);
  }

  const char* modes[] = {"rcf,cold", "rcf,warm", "rcf,cold,reuse", "rcf,warm,reuse", "rcf,cold,presolve"};
  std::vector<std::vector<i64>> reference_cold, reference_warm;
  for (const char* mode : modes) {
    lpbb::Solver s(make(args, mode));
    std::vector<std::vector<i64>> outs;
    std::vector<i64> out(root.size());
    for (auto& b : boxes) {
      lpbb::propagate(s, blackbox::Input(b.data(), b.size()),
                      blackbox::Output(out.data(), out.size()));
      outs.push_back(out);
    }
    std::string m = mode;
    bool is_warm = m.find("warm") != std::string::npos;
    auto& ref = is_warm ? reference_warm : reference_cold;
    long long mismatches = 0;
    if (ref.empty()) ref = outs;
    else if (m.find("presolve") == std::string::npos)
      for (std::size_t k = 0; k < outs.size(); ++k) mismatches += outs[k] != ref[k];
    std::printf("%-18s us/call=%8.1f lp_us/call=%8.1f iter/call=%6.1f fixings/call=%6.2f "
                "failures=%lld mismatches_vs_fresh=%lld\n",
                mode, 1e6 * s.stats.call_seconds / s.stats.calls, 1e6 * s.stats.lp_seconds / s.stats.calls,
                static_cast<double>(s.stats.iterations) / s.stats.calls,
                static_cast<double>(s.stats.fixings) / s.stats.calls, s.stats.failures, mismatches);
  }
  long long differ = 0;
  for (std::size_t k = 0; k < boxes.size(); ++k) differ += reference_cold[k] != reference_warm[k];
  std::printf("cold and warm outputs differ on %lld of %zu boxes\n", differ, boxes.size());
  return 0;
}
