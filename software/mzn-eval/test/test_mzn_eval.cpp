// Smoke test for the evaluator: evaluates main twice on different arguments
// and checks the results, so a broken port fails loudly at install time.
#include <minizinc/minizinc_eval.hh>

#include <cstdlib>
#include <iostream>

int main() {
  const std::string model = R"(
    function tuple(array[int] of int, array[int] of float):
      main(array[int] of int: x, array[int] of float: y) = ([2*xi | xi in x], [yi + 1.0 | yi in y]);
  )";
  MiniZinc::MznEvaluator e;
  e.loadModelString(model);
  for (int round = 0; round < 1000; ++round) {
    long long k = round;
    auto r = e.eval({{1 + k, 2, 3}, {4.0, 5.5}});
    if (r.first != std::vector<long long>{2 + 2 * k, 4, 6} ||
        r.second != std::vector<double>{5.0, 6.5}) {
      std::cerr << "test_mzn_eval: wrong result in round " << round << "\n";
      return EXIT_FAILURE;
    }
  }
  std::cout << "test_mzn_eval: ok\n";
  return EXIT_SUCCESS;
}
