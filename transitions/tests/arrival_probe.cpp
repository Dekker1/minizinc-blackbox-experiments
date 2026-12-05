// Prints arr(t) of one blackbox evaluator, for tests/test_transitions.py. Built
// twice: with -DPROBE_PWL (blackboxes/tdpwl.cpp) and -DPROBE_SINE
// (blackboxes/tdsine.cpp). Input (stdin): the argument count, the fzn_init
// arguments, the number of times, the times. Output: one arrival per line.
#include <cstdio>
#include <iostream>
#include <string>
#include <vector>

#if defined(PROBE_PWL)
#include "../blackboxes/tdpwl.cpp"
#define EVAL(inst, t) (static_cast<Instance*>(inst)->arc->arrival(t))
#else
#include "../blackboxes/tdsine.cpp"
#define EVAL(inst, t) (static_cast<Instance*>(inst)->pair->arrival(t))
#endif

int main() {
  std::size_t na = 0, nt = 0;
  std::cin >> na;
  std::vector<std::string> args(na);
  for (auto& a : args) std::cin >> a;
  std::cin >> nt;
  std::vector<const char*> argv;
  for (auto& a : args) argv.push_back(a.c_str());
  void* inst = fzn_init(argv.data(), na);
  if (inst == nullptr) return 2;
  for (std::size_t k = 0; k < nt; ++k) {
    long long t = 0;
    std::cin >> t;
    std::printf("%lld\n", static_cast<long long>(EVAL(inst, t)));
  }
  return 0;
}
