// Minimum-distance bounds propagator for MiniZinc's blackbox_dll interface.
//
// software/install.sh builds it with CMake (CMakeLists.txt) into
// software/install/lib and writes its absolute path to
// ../models/blackbox_libs.mzn.
//
// From projects/p-dispersion-blackbox/blackbox/cpp/pdisp_bb.cpp, by way of the
// showcase study, which added one thing: the distance matrix may be passed by
// reference, as "@<path>#<checksum>", instead of as text. In pair mode the
// FlatZinc otherwise holds one copy of the n x n matrix per pair of positions
// (18 MB at n = 200, p = 20), which grows as n^2 p^2.
//
// fzn_init receives four arguments from models/pdisp-bb.mzn:
//   n_sites, n_selected, the distance matrix, and the row-major matrix of
//   inclusive pair requirements, comma-separated,
// or two from models/pdisp-bbpair.mzn (pair mode):
//   n_sites and the distance matrix. Then n_selected is 2 and the inclusive
//   requirement of the pair arrives as a fixed extra variable after
//   min_distance.
//
// The distance matrix is either row-major comma-separated text, or
// "@<path>#<checksum>": a binary file (magic "PDD1", int32 n, then n * n int32
// row-major, little-endian; ../instances/generate.py writes it) whose checksum
//   sum over 1-based a, b of distance[a, b] * ((7919 a + 104729 b) mod 1000003)
// must equal the one the model computed from its own distance array. The
// instance files name it by an absolute path (a relative one would be resolved
// against the solver's working directory). Any failure to read or match the
// data aborts the solver: in these models the blackbox is the only link
// between min_distance and the sites, so silently propagating nothing would
// accept wrong solutions.
//
// Each call gets one [lb, ub] pair per variable, in this order (the views of
// ../../common/blackbox/bounds.hpp index them):
//   site[1..p]               the site chosen for each position (1-based)
//   assigned[1..p, 1..n]     0/1, assigned[i, a] <-> site[i] = a
//   min_distance
// and writes the same layout back. The propagation is forward checking, the
// same as in the Python and Rust implementations of
// projects/p-dispersion-blackbox:
//
// * For every assigned position i at site a and every other position j, site
//   b is removed from j (assigned[j, b] <= 0) when
//   distance[a, b] < max(requirement[i, j], lb(min_distance)).
// * min_distance <= max { distance[a, b] : b still possible for j,
//   distance[a, b] >= requirement[i, j] } for every such (i, j).
//
// The propagator never signals failure directly; a conflict shows up as an
// empty interval on an assignment boolean or on min_distance.

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <cstddef>
#include <cstdint>
#include <map>
#include <memory>
#include <mutex>
#include <numeric>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "../../common/blackbox/bounds.hpp"

namespace {

// Immutable instance data, shared by every clone of an instance.
struct Data {
  int n = 0;  // sites
  int p = 0;  // selected positions
  bool pair = false;  // pair mode: p = 2, requirement read from the input
  std::vector<std::int64_t> distance;     // n * n, row-major
  std::vector<std::int64_t> requirement;  // p * p, row-major
  // For each site a, all sites by increasing distance from a. Pruning walks a
  // prefix of this order, the upper bound a prefix of the reverse.
  std::vector<int> nearest;  // n * n

  std::int64_t d(int a, int b) const { return distance[static_cast<std::size_t>(a) * n + b]; }
  std::int64_t r(int i, int j) const { return requirement[static_cast<std::size_t>(i) * p + j]; }
  const int* order(int a) const { return nearest.data() + static_cast<std::size_t>(a) * n; }

  // The variables of a call, by position (see the file comment).
  std::size_t site_var(int i) const { return static_cast<std::size_t>(i); }
  std::size_t assigned_var(int j, int b) const {
    return static_cast<std::size_t>(p) + static_cast<std::size_t>(j) * n + b;
  }
  std::size_t objective_var() const { return static_cast<std::size_t>(p) + static_cast<std::size_t>(p) * n; }
  std::size_t variables() const { return objective_var() + 1 + (pair ? 1 : 0); }

  // The bounds of those variables in an Input or an Output.
  template <class View> auto site(const View& v, int i) const { return v[site_var(i)]; }
  template <class View> auto assignment(const View& v, int j, int b) const { return v[assigned_var(j, b)]; }
  template <class View> auto objective(const View& v) const { return v[objective_var()]; }

  // Inclusive requirement between positions i and j for this call.
  std::int64_t required(const blackbox::Input& in, int i, int j) const {
    return pair ? in[objective_var() + 1].lb() : r(i, j);
  }
};

std::vector<std::int64_t> parse_list(const char* text) {
  std::vector<std::int64_t> values;
  std::stringstream stream(text);
  std::string token;
  while (std::getline(stream, token, ',')) values.push_back(std::stoll(token));
  return values;
}

[[noreturn]] void die(const std::string& message) {
  std::fprintf(stderr, "pdisp_bb: %s\n", message.c_str());
  std::fflush(stderr);
  std::abort();
}

std::int64_t checksum(const std::vector<std::int64_t>& distance, int n) {
  std::int64_t sum = 0;
  for (int a = 1; a <= n; ++a) {
    for (int b = 1; b <= n; ++b) {
      sum += distance[static_cast<std::size_t>(a - 1) * n + (b - 1)] * ((7919LL * a + 104729LL * b) % 1000003LL);
    }
  }
  return sum;
}

// Text, or a reference "@path#checksum" to a binary matrix file.
std::vector<std::int64_t> read_distance(const char* text, int n) {
  if (text[0] != '@') return parse_list(text);
  std::string ref(text + 1);
  const auto hash = ref.rfind('#');
  if (hash == std::string::npos) die("distance reference lacks #checksum: " + ref);
  const std::string path = ref.substr(0, hash);
  const std::int64_t expected = std::stoll(ref.substr(hash + 1));
  std::ifstream in(path, std::ios::binary);
  if (!in) die("cannot open distance file " + path);
  char magic[4];
  std::int32_t file_n = 0;
  in.read(magic, 4);
  in.read(reinterpret_cast<char*>(&file_n), 4);
  if (!in || std::memcmp(magic, "PDD1", 4) != 0) die("bad distance file header in " + path);
  if (file_n != n) die("distance file " + path + " has n = " + std::to_string(file_n) + ", expected " + std::to_string(n));
  const auto count = static_cast<std::size_t>(n) * n;
  std::vector<std::int32_t> raw(count);
  in.read(reinterpret_cast<char*>(raw.data()), static_cast<std::streamsize>(count * 4));
  if (!in) die("distance file " + path + " is truncated");
  std::vector<std::int64_t> distance(raw.begin(), raw.end());
  const std::int64_t actual = checksum(distance, n);
  if (actual != expected) {
    die("distance file " + path + " checksum " + std::to_string(actual) + " does not match the model's " + std::to_string(expected));
  }
  return distance;
}

std::shared_ptr<const Data> parse_data(const char** args, std::size_t args_size) {
  if (args_size != 4 && args_size != 2) throw std::invalid_argument("pdisp_bb: expected two or four arguments");
  auto data = std::make_shared<Data>();
  data->pair = args_size == 2;
  data->n = std::stoi(args[0]);
  data->p = data->pair ? 2 : std::stoi(args[1]);
  data->distance = read_distance(args[data->pair ? 1 : 2], data->n);
  data->requirement = data->pair ? std::vector<std::int64_t>(4, 0) : parse_list(args[3]);
  const auto n = static_cast<std::size_t>(data->n);
  const auto p = static_cast<std::size_t>(data->p);
  if (data->distance.size() != n * n || data->requirement.size() != p * p) {
    throw std::invalid_argument("pdisp_bb: matrix sizes do not match n_sites and n_selected");
  }
  data->nearest.resize(n * n);
  for (int a = 0; a < data->n; ++a) {
    int* row = data->nearest.data() + static_cast<std::size_t>(a) * n;
    std::iota(row, row + n, 0);
    std::stable_sort(row, row + n, [&](int x, int y) { return data->d(a, x) < data->d(a, y); });
  }
  return data;
}

// The pairwise model posts one constraint per pair of positions, all with the
// same arguments. Parsed data is shared between them while any is alive.
std::shared_ptr<const Data> make_data(const char** args, std::size_t args_size) {
  static std::mutex mutex;
  static std::map<std::string, std::weak_ptr<const Data>> cache;
  std::string key;
  for (std::size_t k = 0; k < args_size; ++k) key.append(args[k]).push_back('\n');
  std::lock_guard<std::mutex> lock(mutex);
  if (auto cached = cache[key].lock()) return cached;
  auto data = parse_data(args, args_size);
  cache[key] = data;
  return data;
}

// The per-constraint instance. Clones share the immutable data.
struct Instance {
  std::shared_ptr<const Data> data;
};

// Tightens out, which starts as a copy of in.
void propagate(const Data& g, const blackbox::Input& in, const blackbox::Output& out) {
  const std::int64_t z_lb = g.objective(in).lb();
  std::int64_t z_ub = g.objective(in).ub();
  for (int i = 0; i < g.p; ++i) {
    const blackbox::Bounds site = g.site(in, i);
    if (!site.assigned()) continue;
    const int a = static_cast<int>(site.value()) - 1;
    const int* order = g.order(a);
    for (int j = 0; j < g.p; ++j) {
      if (j == i) continue;
      const std::int64_t required = g.required(in, i, j);
      const std::int64_t threshold = std::max(required, z_lb);
      // Forward pruning: every site closer than the threshold.
      for (int k = 0; k < g.n && g.d(a, order[k]) < threshold; ++k) {
        g.assignment(out, j, order[k]).set_ub(0);
      }
      // Upper bound: the farthest site still possible for j.
      for (int k = g.n - 1; k >= 0; --k) {
        const int b = order[k];
        if (g.assignment(in, j, b).ub() != 0) {
          const std::int64_t dist = g.d(a, b);
          if (dist >= required && dist < z_ub) z_ub = dist;
          break;
        }
      }
    }
  }
  g.objective(out).set_ub(z_ub);
}

}  // namespace

#if defined(_WIN32)
#define FZN_BLACKBOX_EXPORT __declspec(dllexport)
#define FZN_BLACKBOX_CALL __stdcall
#else
#define FZN_BLACKBOX_EXPORT __attribute__((visibility("default")))
#define FZN_BLACKBOX_CALL
#endif

extern "C" {

FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_init(const char** args, std::size_t args_size) noexcept {
  try {
    return new Instance{make_data(args, args_size)};
  } catch (const std::exception& e) {
    die(std::string("fzn_init failed: ") + e.what());
  } catch (...) {
    die("fzn_init failed");
  }
}

FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_clone(void* instance) noexcept {
  if (instance == nullptr) return nullptr;
  try {
    return new Instance{static_cast<Instance*>(instance)->data};
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_free(void* instance) noexcept {
  delete static_cast<Instance*>(instance);
}

// A size mismatch means the model and the library disagree on the layout;
// abort rather than accept wrong solutions (see the file comment).
FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_blackbox(
    void* instance,
    const std::int64_t* int_in, std::size_t int_in_size,
    const double* /*float_in*/, std::size_t /*float_in_size*/,
    std::int64_t* int_out, std::size_t int_out_size,
    double* /*float_out*/, std::size_t /*float_out_size*/) noexcept {
  const blackbox::Input in(int_in, int_in_size);
  const blackbox::Output out(int_out, int_out_size);
  out.copy_from(in);
  if (instance == nullptr) die("fzn_blackbox called without an instance");
  const Data& data = *static_cast<Instance*>(instance)->data;
  const std::size_t size = 2 * data.variables();
  if (in.size() != size || out.size() != size) die("variable count does not match the data");
  propagate(data, in, out);
}

}  // extern "C"
