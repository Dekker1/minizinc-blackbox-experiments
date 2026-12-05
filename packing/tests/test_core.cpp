// Unit tests for the packing propagators against brute force.
//
//   uv run pytest packing/tests   (builds it with CMake and runs it)
//
// 1. The two orders on W x H boards: numbering is injective with cell() as
//    inverse, next/prev in a box agree with a linear scan, range boxes hold
//    every cell of the range.
// 2. The order propagator: the new position bounds equal the first and last
//    index that brute force finds admissible, coordinates stay sound, and
//    fixed positions fix the coordinates.
// 3. The wasted-space test: it never rejects a placement that brute-force
//    search can complete, and the side bound never exceeds the smallest
//    side brute force can complete to. It equals a direct restatement.
// 4. The 1D strip test: the same soundness checks with some x fixed, and
//    it accepts every valid packing with any subset of x fixed.
// 5. The C interface: bad arguments and size mismatches leave bounds alone.

#include <cstdint>
#include <cstdio>
#include <algorithm>
#include <cstdlib>
#include <functional>
#include <random>
#include <string>
#include <vector>

#include "../blackboxes/packing_core.hpp"

extern "C" {
void* fzn_init(const char** args, std::size_t args_size);
void fzn_free(void* instance);
void fzn_blackbox(void* instance, const std::int64_t* int_in, std::size_t int_in_size, const double* float_in,
                  std::size_t float_in_size, std::int64_t* int_out, std::size_t int_out_size, double* float_out,
                  std::size_t float_out_size);
}

using namespace packing;

static int failures = 0;
static long checks = 0;

#define CHECK(cond, ...)                                  \
  do {                                                    \
    ++checks;                                             \
    if (!(cond)) {                                        \
      ++failures;                                         \
      if (failures < 20) {                                \
        std::fprintf(stderr, "FAIL %s:%d: ", __FILE__, __LINE__); \
        std::fprintf(stderr, __VA_ARGS__);                \
        std::fprintf(stderr, "\n");                       \
      }                                                   \
    }                                                     \
  } while (0)

static const char* name(OrderKind k) { return k == OrderKind::ColumnMajor ? "colmajor" : "chebyshev"; }

static void test_orders(std::mt19937& rng) {
  for (OrderKind kind : {OrderKind::ColumnMajor, OrderKind::Chebyshev}) {
    for (int width = 1; width <= 15; ++width) {
      for (int height = 1; height <= 15; height += (width % 3 == 0 ? 1 : 4)) {
        const Order o(kind, width, height);
        // Injective numbering of the board cells, inverse by cell().
        std::vector<int> seen(static_cast<std::size_t>(o.size()), 0);
        for (int x = 0; x < width; ++x) {
          for (int y = 0; y < height; ++y) {
            const i64 h = o.index({x, y});
            CHECK(h >= 0 && h < o.size(), "%s %dx%d index out of range", name(kind), width, height);
            if (h < 0 || h >= o.size()) continue;
            CHECK(seen[static_cast<std::size_t>(h)]++ == 0, "%s %dx%d duplicate index", name(kind), width, height);
            const Cell c = o.cell(h);
            CHECK(c.x == x && c.y == y, "%s %dx%d cell(index) mismatch", name(kind), width, height);
          }
        }
        // next/prev in box and range boxes against a scan.
        for (int t = 0; t < 200; ++t) {
          std::uniform_int_distribution<int> cx(-2, width + 1), cy(-2, height + 1);
          int x0 = cx(rng), x1 = cx(rng), y0 = cy(rng), y1 = cy(rng);
          if (t % 5 != 0) {  // mostly non-empty boxes
            if (x0 > x1) std::swap(x0, x1);
            if (y0 > y1) std::swap(y0, y1);
          }
          const Box box{x0, x1, y0, y1};
          std::uniform_int_distribution<i64> idx(-1, o.size());
          const i64 h = idx(rng);
          i64 want_next = -1, want_prev = -1;
          for (i64 k = std::max<i64>(h, 0); k < o.size(); ++k) {
            const Cell c = o.cell(k);
            if (o.on_board(c) && box.contains(c)) { want_next = k; break; }
          }
          for (i64 k = std::min<i64>(h, o.size() - 1); k >= 0; --k) {
            const Cell c = o.cell(k);
            if (o.on_board(c) && box.contains(c)) { want_prev = k; break; }
          }
          const i64 got_next = o.next_in_box(h, box), got_prev = o.prev_in_box(h, box);
          CHECK(got_next == want_next, "%s %dx%d next_in_box(%lld) = %lld, want %lld", name(kind), width, height,
                (long long)h, (long long)got_next, (long long)want_next);
          CHECK(got_prev == want_prev, "%s %dx%d prev_in_box(%lld) = %lld, want %lld", name(kind), width, height,
                (long long)h, (long long)got_prev, (long long)want_prev);

          i64 lb = idx(rng), ub = idx(rng);
          lb = std::max<i64>(0, std::min(lb, o.size() - 1));
          ub = std::max<i64>(0, std::min(ub, o.size() - 1));
          if (lb > ub) std::swap(lb, ub);
          const Box r = o.range_box(lb, ub);
          for (i64 k = lb; k <= ub; ++k) {
            const Cell c = o.cell(k);
            if (o.on_board(c)) CHECK(r.contains(c), "%s %dx%d range_box misses a cell", name(kind), width, height);
          }
        }
      }
    }
  }
}

// A random placement on a w x h board: some squares placed without overlap,
// others free.
struct Scenario {
  int width, height;
  std::vector<int> sizes;
  std::vector<Cell> corner;
  std::vector<char> placed;
};

static Scenario random_scenario(std::mt19937& rng, int width, int height, int count, int max_size,
                                double place_prob) {
  Scenario sc{width, height, {}, {}, {}};
  std::uniform_int_distribution<int> size_dist(1, max_size);
  for (int i = 0; i < count; ++i) sc.sizes.push_back(size_dist(rng));
  std::sort(sc.sizes.rbegin(), sc.sizes.rend());
  sc.corner.assign(sc.sizes.size(), Cell{0, 0});
  sc.placed.assign(sc.sizes.size(), 0);
  std::uniform_real_distribution<double> u(0, 1);
  std::vector<char> grid(static_cast<std::size_t>(width) * height, 0);
  for (std::size_t i = 0; i < sc.sizes.size(); ++i) {
    if (u(rng) >= place_prob) continue;
    const int s = sc.sizes[i];
    if (s > width || s > height) continue;
    std::uniform_int_distribution<int> cx(0, width - s), cy(0, height - s);
    for (int attempt = 0; attempt < 20; ++attempt) {
      const int x = cx(rng), y = cy(rng);
      bool free = true;
      for (int a = x; a < x + s && free; ++a)
        for (int b = y; b < y + s && free; ++b) free = !grid[static_cast<std::size_t>(a) * height + b];
      if (!free) continue;
      for (int a = x; a < x + s; ++a)
        for (int b = y; b < y + s; ++b) grid[static_cast<std::size_t>(a) * height + b] = 1;
      sc.corner[i] = {x, y};
      sc.placed[i] = 1;
      break;
    }
  }
  return sc;
}

static bool overlaps(Cell a, int sa, Cell b, int sb) {
  return a.x < b.x + sb && b.x < a.x + sa && a.y < b.y + sb && b.y < a.y + sa;
}

static void test_order_propagator(std::mt19937& rng) {
  Occupancy occ;
  for (OrderKind kind : {OrderKind::ColumnMajor, OrderKind::Chebyshev}) {
    for (int t = 0; t < 4000; ++t) {
      std::uniform_int_distribution<int> board_dist(3, 13);
      const int width = board_dist(rng);
      const int height = t % 3 == 0 ? width : board_dist(rng);
      const Order o(kind, width, height);
      const Scenario sc =
          random_scenario(rng, width, height, 2 + t % 6, std::max(1, std::min(width, height) / 2), 0.5);
      const std::size_t n = sc.sizes.size();
      OrderState st;
      std::uniform_int_distribution<i64> idx(0, o.size() - 1);
      std::uniform_int_distribution<int> cx(0, width - 1), cy(0, height - 1);
      std::uniform_int_distribution<int> side_dist(1, std::max(width, height));
      st.side = {1, side_dist(rng)};
      if (t % 3 == 0) st.side.ub = std::max(width, height);
      for (std::size_t i = 0; i < n; ++i) {
        if (sc.placed[i]) {
          const i64 h = o.index(sc.corner[i]);
          if (t % 4 == 0) {  // placed through the coordinates only
            st.position.push_back({0, o.size() - 1});
            st.x.push_back({sc.corner[i].x, sc.corner[i].x});
            st.y.push_back({sc.corner[i].y, sc.corner[i].y});
          } else {
            st.position.push_back({h, h});
            st.x.push_back({0, width - 1});
            st.y.push_back({0, height - 1});
          }
        } else {
          i64 lb = idx(rng), ub = idx(rng);
          if (lb > ub) std::swap(lb, ub);
          if (t % 2 == 0) { lb = 0; ub = o.size() - 1; }
          if (lb == ub) ub = std::min(o.size() - 1, ub + 1), lb = ub - 1;
          int x0 = cx(rng), x1 = cx(rng), y0 = cy(rng), y1 = cy(rng);
          if (x0 > x1) std::swap(x0, x1);
          if (y0 > y1) std::swap(y0, y1);
          if (t % 2 == 1) { x0 = 0; x1 = width - 1; y0 = 0; y1 = height - 1; }
          if (x0 == x1 && y0 == y1) {
            if (width > 1) x1 = std::min(width - 1, x1 + 1), x0 = x1 - 1;
            else y1 = std::min(height - 1, y1 + 1), y0 = y1 - 1;
          }
          st.position.push_back({lb, ub});
          st.x.push_back({x0, x1});
          st.y.push_back({y0, y1});
        }
      }
      const OrderState in = st;
      propagate_order(o, sc.sizes, st, occ);

      const int wcap = static_cast<int>(std::min<i64>(in.side.ub, width));
      const int hcap = static_cast<int>(std::min<i64>(in.side.ub, height));
      for (std::size_t i = 0; i < n; ++i) {
        if (sc.placed[i]) {
          if (in.position[i].fixed()) {
            CHECK(st.x[i].lb == sc.corner[i].x && st.x[i].ub == sc.corner[i].x && st.y[i].lb == sc.corner[i].y &&
                      st.y[i].ub == sc.corner[i].y,
                  "%s fixed position does not fix coordinates", name(kind));
          } else {
            const i64 h = o.index(sc.corner[i]);
            CHECK(st.position[i].lb == h && st.position[i].ub == h, "%s fixed coordinates do not fix position",
                  name(kind));
          }
          continue;
        }
        // Brute force: admissible indices in [lb, ub].
        i64 first = -1, last = -1;
        for (i64 h = in.position[i].lb; h <= in.position[i].ub; ++h) {
          const Cell c = o.cell(h);
          const int s = sc.sizes[i];
          if (!o.on_board(c) || c.x < in.x[i].lb || c.x > in.x[i].ub || c.y < in.y[i].lb || c.y > in.y[i].ub)
            continue;
          if (c.x + s > wcap || c.y + s > hcap) continue;
          bool free = true;
          for (std::size_t j = 0; j < n && free; ++j) {
            if (sc.placed[j] && overlaps(c, s, sc.corner[j], sc.sizes[j])) free = false;
          }
          if (!free) continue;
          if (first < 0) first = h;
          last = h;
        }
        if (first < 0) {
          CHECK(st.position[i].empty(), "%s expected failure for square %zu", name(kind), i);
        } else {
          CHECK(st.position[i].lb == first && st.position[i].ub == last,
                "%s %dx%d square %zu: got [%lld, %lld], want [%lld, %lld]", name(kind), width, height, i,
                (long long)st.position[i].lb, (long long)st.position[i].ub, (long long)first, (long long)last);
          // Coordinates must keep every on-board cell of the input range.
          for (i64 h = in.position[i].lb; h <= in.position[i].ub; ++h) {
            const Cell c = o.cell(h);
            if (!o.on_board(c) || c.x < in.x[i].lb || c.x > in.x[i].ub || c.y < in.y[i].lb || c.y > in.y[i].ub)
              continue;
            CHECK(st.x[i].lb <= c.x && c.x <= st.x[i].ub && st.y[i].lb <= c.y && c.y <= st.y[i].ub,
                  "%s coordinates lost a cell", name(kind));
          }
        }
      }
    }
  }
}

// Can the unplaced squares be added inside a w x h board? A square with
// xfix set has its x coordinate fixed to corner.x (y free); placed squares
// are fixed in both.
static bool completable(int width, int height, const std::vector<int>& sizes, std::vector<Cell> corner,
                        std::vector<char> placed, const std::vector<char>& xfix = {}) {
  for (std::size_t i = 0; i < sizes.size(); ++i) {
    if (placed[i] && (corner[i].x + sizes[i] > width || corner[i].y + sizes[i] > height)) return false;
  }
  std::function<bool(std::size_t)> place = [&](std::size_t i) -> bool {
    if (i == sizes.size()) return true;
    if (placed[i]) return place(i + 1);
    const int s = sizes[i];
    const bool fx = !xfix.empty() && xfix[i];
    for (int x = fx ? corner[i].x : 0; x + s <= width && (!fx || x == corner[i].x); ++x) {
      for (int y = 0; y + s <= height; ++y) {
        bool ok = true;
        for (std::size_t j = 0; j < sizes.size() && ok; ++j) {
          if (placed[j] && overlaps({x, y}, s, corner[j], sizes[j])) ok = false;
        }
        if (!ok) continue;
        const Cell keep = corner[i];
        placed[i] = 1;
        corner[i] = {x, y};
        if (place(i + 1)) return true;
        placed[i] = 0;
        corner[i] = keep;
      }
    }
    return false;
  };
  return place(0);
}

// Direct restatement of the 2D waste test: for each empty cell, walk the
// four directions to find its runs; then check the suffix inequalities.
static bool naive_waste(int width, int height, const std::vector<int>& sizes, const std::vector<Cell>& corner,
                        const std::vector<char>& placed) {
  std::vector<char> occ(static_cast<std::size_t>(width) * height, 0);
  for (std::size_t i = 0; i < sizes.size(); ++i) {
    if (!placed[i]) continue;
    if (corner[i].x + sizes[i] > width || corner[i].y + sizes[i] > height) return false;
    for (int a = corner[i].x; a < corner[i].x + sizes[i]; ++a)
      for (int b = corner[i].y; b < corner[i].y + sizes[i]; ++b) occ[static_cast<std::size_t>(a) * height + b] = 1;
  }
  const auto empty = [&](int a, int b) {
    return a >= 0 && b >= 0 && a < width && b < height && !occ[static_cast<std::size_t>(a) * height + b];
  };
  for (int h = 1; h <= std::max(width, height); ++h) {
    long need = 0, have = 0;
    for (std::size_t i = 0; i < sizes.size(); ++i)
      if (!placed[i] && sizes[i] >= h) need += long{sizes[i]} * sizes[i];
    if (need == 0) continue;
    for (int a = 0; a < width; ++a) {
      for (int b = 0; b < height; ++b) {
        if (!empty(a, b)) continue;
        int v = 1, w = 1;
        for (int k = b - 1; empty(a, k); --k) ++v;
        for (int k = b + 1; empty(a, k); ++k) ++v;
        for (int k = a - 1; empty(k, b); --k) ++w;
        for (int k = a + 1; empty(k, b); ++k) ++w;
        if (std::min(v, w) >= h) ++have;
      }
    }
    if (need > have) return false;
  }
  return true;
}

// Direct restatement of the strip test along x.
static bool naive_strip(int width, int length, const std::vector<int>& sizes, const std::vector<i64>& coord,
                        const std::vector<char>& fixed) {
  std::vector<long> room(static_cast<std::size_t>(std::max(width, 0)), length);
  for (std::size_t i = 0; i < sizes.size(); ++i) {
    if (!fixed[i]) continue;
    if (coord[i] < 0 || coord[i] + sizes[i] > width || sizes[i] > length) return false;
    for (int c = static_cast<int>(coord[i]); c < coord[i] + sizes[i]; ++c) room[static_cast<std::size_t>(c)] -= sizes[i];
  }
  for (long r : room)
    if (r < 0) return false;
  for (int t = 1; t <= 64; ++t) {
    long need = 0;
    for (std::size_t i = 0; i < sizes.size(); ++i)
      if (!fixed[i] && sizes[i] >= t) need += long{sizes[i]} * sizes[i];
    if (need == 0) continue;
    long have = 0;
    for (int c = 0; c < width; ++c) {
      if (room[static_cast<std::size_t>(c)] < t) continue;
      int lo = c, hi = c;
      while (lo - 1 >= 0 && room[static_cast<std::size_t>(lo - 1)] >= t) --lo;
      while (hi + 1 < width && room[static_cast<std::size_t>(hi + 1)] >= t) ++hi;
      if (hi - lo + 1 >= t) have += room[static_cast<std::size_t>(c)];
    }
    if (need > have) return false;
  }
  return true;
}

static void test_waste(std::mt19937& rng) {
  WasteScratch scr;
  int pruned = 0, infeasible = 0, total = 0;
  for (int t = 0; t < 4000; ++t) {
    std::uniform_int_distribution<int> board_dist(3, 7);
    const int width = board_dist(rng);
    const int height = t % 2 == 0 ? width : board_dist(rng);
    const Scenario sc = random_scenario(rng, width, height, 3 + t % 5, 3, 0.4);
    const bool can = completable(width, height, sc.sizes, sc.corner, sc.placed);
    const bool pass = waste_feasible(width, height, sc.sizes, sc.corner, sc.placed, scr.occ, scr.capacity);
    ++total;
    if (!can) ++infeasible;
    if (!pass) ++pruned;
    CHECK(!can || pass, "waste test rejects a completable placement (%dx%d)", width, height);
    CHECK(pass == naive_waste(width, height, sc.sizes, sc.corner, sc.placed), "waste test differs from restatement");

    // Side bound on a square board: never above the smallest completable side.
    if (width == height) {
      WasteState st;
      for (std::size_t i = 0; i < sc.sizes.size(); ++i) {
        if (sc.placed[i]) {
          st.x.push_back({sc.corner[i].x, sc.corner[i].x});
          st.y.push_back({sc.corner[i].y, sc.corner[i].y});
        } else {
          st.x.push_back({0, width - 1});
          st.y.push_back({0, width - 1});
        }
      }
      st.side = {1, width};
      propagate_waste(WasteKind::Area2D, width, height, sc.sizes, st, scr);
      int smallest = -1;
      for (int s = 1; s <= width; ++s) {
        if (completable(s, s, sc.sizes, sc.corner, sc.placed)) { smallest = s; break; }
      }
      if (smallest >= 0) {
        CHECK(!st.side.empty() && st.side.lb <= smallest, "side bound %lld above completable %d",
              (long long)st.side.lb, smallest);
      }
    }
  }
  std::printf("waste 2D: %d scenarios, %d not completable, %d rejected by the test\n", total, infeasible, pruned);
}

static void test_strip(std::mt19937& rng) {
  WasteScratch scr;
  int pruned = 0, infeasible = 0, total = 0, sound_cases = 0;
  for (int t = 0; t < 4000; ++t) {
    std::uniform_int_distribution<int> board_dist(3, 7);
    const int width = board_dist(rng);
    const int height = t % 2 == 0 ? width : board_dist(rng);
    // Fix the x of some squares at random (any column on the board): the
    // test must accept whenever brute force can complete the packing.
    Scenario sc = random_scenario(rng, width, height, 3 + t % 5, 3, 0.0);
    const std::size_t n = sc.sizes.size();
    std::vector<char> xfix(n, 0), none(n, 0);
    std::vector<i64> coord(n, 0);
    std::uniform_real_distribution<double> u(0, 1);
    for (std::size_t i = 0; i < n; ++i) {
      if (u(rng) < 0.4 && sc.sizes[i] <= width) {
        std::uniform_int_distribution<int> cx(0, width - sc.sizes[i]);
        xfix[i] = 1;
        sc.corner[i].x = cx(rng);
        coord[i] = sc.corner[i].x;
      }
    }
    const bool can = completable(width, height, sc.sizes, sc.corner, none, xfix);
    const bool pass = strip_feasible(width, height, sc.sizes, coord, xfix, scr.room);
    ++total;
    if (!can) ++infeasible;
    if (!pass) ++pruned;
    CHECK(!can || pass, "strip test rejects a completable placement (%dx%d)", width, height);
    CHECK(pass == naive_strip(width, height, sc.sizes, coord, xfix), "strip test differs from restatement");

    // Soundness on full packings: fix the x of a subset of a valid packing.
    const Scenario full = random_scenario(rng, width, height, 3 + t % 5, 3, 1.0);
    std::vector<int> sizes;
    std::vector<i64> c2;
    std::vector<char> f2;
    for (std::size_t i = 0; i < full.sizes.size(); ++i) {
      if (!full.placed[i]) continue;
      sizes.push_back(full.sizes[i]);
      c2.push_back(full.corner[i].x);
      f2.push_back(u(rng) < 0.5);
    }
    if (!sizes.empty()) {
      ++sound_cases;
      CHECK(strip_feasible(width, height, sizes, c2, f2, scr.room), "strip test rejects a valid packing");
    }

    // Side bound on a square board (both axes): never above the smallest
    // completable side with the same x fixings.
    if (width == height) {
      WasteState st;
      for (std::size_t i = 0; i < n; ++i) {
        st.x.push_back(xfix[i] ? Interval{coord[i], coord[i]} : Interval{0, width - 1});
        st.y.push_back({0, width - 1});
      }
      st.side = {1, width};
      propagate_waste(WasteKind::Strip1D, width, height, sc.sizes, st, scr);
      int smallest = -1;
      for (int s = 1; s <= width; ++s) {
        if (completable(s, s, sc.sizes, sc.corner, none, xfix)) { smallest = s; break; }
      }
      if (smallest >= 0) {
        CHECK(!st.side.empty() && st.side.lb <= smallest, "strip side bound %lld above completable %d",
              (long long)st.side.lb, smallest);
      }
    }
  }
  std::printf("strip 1D: %d scenarios, %d not completable, %d rejected; %d valid packings accepted\n", total,
              infeasible, pruned, sound_cases);
}

static void test_interface() {
  // Bad arguments: fzn_init returns null and the bounds pass through.
  const char* bad[] = {"hilbert", "5", "5", "2,1"};
  void* none = fzn_init(bad, 4);
  CHECK(none == nullptr, "unknown mode accepted");
  const char* bad2[] = {"colmajor", "5", "1", "2,1"};
  CHECK(fzn_init(bad2, 4) == nullptr, "square larger than the board accepted");
  std::int64_t in[14] = {0, 24, 0, 24, 0, 4, 0, 4, 0, 4, 0, 4, 1, 5};
  std::int64_t out[14];
  fzn_blackbox(none, in, 14, nullptr, 0, out, 14, nullptr, 0);
  CHECK(std::equal(in, in + 14, out), "null instance changed bounds");

  const char* good[] = {"colmajor", "5", "5", "2,1"};
  void* inst = fzn_init(good, 4);
  CHECK(inst != nullptr, "valid arguments rejected");
  fzn_blackbox(inst, in, 12, nullptr, 0, out, 12, nullptr, 0);  // wrong size
  CHECK(std::equal(in, in + 12, out), "size mismatch changed bounds");
  // Square 1 (size 2) placed at index 0 = (0, 0): square 2 must skip cells
  // 0 and 1 of column 0 and land on (0, 2) = index 2.
  std::int64_t in2[14] = {0, 0, 0, 24, 0, 4, 0, 4, 0, 4, 0, 4, 1, 5};
  fzn_blackbox(inst, in2, 14, nullptr, 0, out, 14, nullptr, 0);
  CHECK(out[2] == 2, "next free position: got %lld, want 2", (long long)out[2]);
  CHECK(out[4] == 0 && out[5] == 0 && out[8] == 0 && out[9] == 0, "fixed position did not fix coordinates");
  fzn_free(inst);

  // Rectangle 3 x 2 (column-major index x * 2 + y): size-2 square at
  // (0, 0) leaves only column 2 for the size-1 square: index 4.
  const char* rect[] = {"colmajor", "3", "2", "2,1"};
  void* r = fzn_init(rect, 4);
  CHECK(r != nullptr, "rectangle rejected");
  std::int64_t in3[14] = {0, 0, 0, 5, 0, 2, 0, 2, 0, 1, 0, 1, 3, 3};
  fzn_blackbox(r, in3, 14, nullptr, 0, out, 14, nullptr, 0);
  CHECK(out[2] == 4 && out[3] == 5, "rectangle next free: got [%lld, %lld], want [4, 5]", (long long)out[2],
        (long long)out[3]);
  fzn_free(r);

  // Strip mode on a 3 x 3 board with side in [2, 3]: squares 2 and 2 can't
  // both fit in side 3 if x of the first is fixed at 1 (columns 1, 2 have
  // room 1 < 2, column 0 is a single strip): side must fail.
  const char* strip[] = {"strip", "3", "3", "2,2"};
  void* sp = fzn_init(strip, 4);
  CHECK(sp != nullptr, "strip mode rejected");
  std::int64_t in4[10] = {1, 1, 0, 1, 0, 1, 0, 1, 2, 3};
  fzn_blackbox(sp, in4, 10, nullptr, 0, out, 10, nullptr, 0);
  CHECK(out[8] > out[9], "strip mode did not fail: side [%lld, %lld]", (long long)out[8], (long long)out[9]);
  fzn_free(sp);
}

int main() {
  std::mt19937 rng(20261203);
  test_orders(rng);
  test_order_propagator(rng);
  test_waste(rng);
  test_strip(rng);
  test_interface();
  std::printf("%ld checks, %d failures\n", checks, failures);
  return failures == 0 ? 0 : 1;
}
