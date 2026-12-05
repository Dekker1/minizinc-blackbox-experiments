// Placement orderings and wasted-space reasoning for square packing.
//
// The propagation code of the blackbox library (packing_bb.cpp), kept in a
// header so that tests/test_core.cpp can test it directly against brute
// force. Everything here is a pure function of its arguments.
//
// Squares are placed on a board of W columns and H rows with 0-based cells.
// A square of size s with lower-left corner (x, y) covers [x, x + s) x
// [y, y + s). The model's variable `side` caps both coordinates as well:
// x + s <= min(W, side) and y + s <= min(H, side). For the smallest
// enclosing square, W = H and side is the objective; for a fixed rectangle,
// side is fixed to max(W, H) and plays no role.
//
// Two orders number the cells with a 1D position:
//
// * column-major (left-bottom): x * H + y;
// * Chebyshev shells on the G x G grid, G = max(W, H): shell k = max(x, y)
//   starts at k * k, the top strip (x < k, y = k) left to right, then the
//   right strip (x = k, y <= k) bottom to top. This is the order of the
//   minimizing partridge post. On a non-square board some indices name
//   cells outside the board; they are never admissible.
//
// The library is derived from ../../02-packing-orderings (prototype round),
// generalised to rectangular boards, without the Hilbert order, and with a
// 1D wasted-space bound for searches that fix one axis first.

#pragma once

#include <algorithm>
#include <cstdint>
#include <vector>

namespace packing {

using i64 = std::int64_t;

struct Cell {
  int x;
  int y;
};

// An inclusive box of cells. Empty when x0 > x1 or y0 > y1.
struct Box {
  int x0, x1, y0, y1;
  bool empty() const { return x0 > x1 || y0 > y1; }
  bool contains(Cell c) const { return x0 <= c.x && c.x <= x1 && y0 <= c.y && c.y <= y1; }
};

enum class OrderKind { ColumnMajor, Chebyshev };

// A numbering of the cells of a W x H board. Indices run over 0..size()-1.
class Order {
 public:
  Order(OrderKind kind, int width, int height)
      : kind_(kind), width_(width), height_(height), grid_(std::max(width, height)) {}

  OrderKind kind() const { return kind_; }
  int width() const { return width_; }
  int height() const { return height_; }

  i64 size() const {
    if (kind_ == OrderKind::Chebyshev) return i64{grid_} * grid_;
    return i64{width_} * height_;
  }

  bool on_board(Cell c) const { return c.x >= 0 && c.y >= 0 && c.x < width_ && c.y < height_; }

  i64 index(Cell c) const {
    if (kind_ == OrderKind::ColumnMajor) return i64{c.x} * height_ + c.y;
    const i64 k = std::max(c.x, c.y);
    return c.x < c.y ? k * k + c.x : k * k + k + c.y;
  }

  Cell cell(i64 h) const {
    if (kind_ == OrderKind::ColumnMajor) {
      return {static_cast<int>(h / height_), static_cast<int>(h % height_)};
    }
    const i64 k = shell(h);
    const i64 offset = h - k * k;
    if (offset < k) return {static_cast<int>(offset), static_cast<int>(k)};
    return {static_cast<int>(k), static_cast<int>(offset - k)};
  }

  // The smallest index >= h whose cell lies in box (and on the board), or -1.
  i64 next_in_box(i64 h, Box box) const {
    box = clip(box);
    if (box.empty() || h >= size()) return -1;
    h = std::max<i64>(h, 0);
    if (kind_ == OrderKind::Chebyshev) return chebyshev_next(h, box);
    i64 x = h / height_;
    i64 y = h % height_;
    if (x < box.x0) {
      x = box.x0;
      y = box.y0;
    } else if (y < box.y0) {
      y = box.y0;
    } else if (y > box.y1) {
      ++x;
      y = box.y0;
    }
    if (x > box.x1) return -1;
    return x * height_ + y;
  }

  // The largest index <= h whose cell lies in box (and on the board), or -1.
  i64 prev_in_box(i64 h, Box box) const {
    box = clip(box);
    if (box.empty() || h < 0) return -1;
    h = std::min<i64>(h, size() - 1);
    if (kind_ == OrderKind::Chebyshev) return chebyshev_prev(h, box);
    i64 x = h / height_;
    i64 y = h % height_;
    if (x > box.x1) {
      x = box.x1;
      y = box.y1;
    } else if (y > box.y1) {
      y = box.y1;
    } else if (y < box.y0) {
      --x;
      y = box.y1;
    }
    if (x < box.x0) return -1;
    return x * height_ + y;
  }

  // A box containing every on-board cell whose index lies in [lb, ub].
  Box range_box(i64 lb, i64 ub) const {
    if (kind_ == OrderKind::ColumnMajor) {
      if (lb / height_ == ub / height_) {
        return {static_cast<int>(lb / height_), static_cast<int>(ub / height_), static_cast<int>(lb % height_),
                static_cast<int>(ub % height_)};
      }
      return {static_cast<int>(lb / height_), static_cast<int>(ub / height_), 0, height_ - 1};
    }
    const int k = static_cast<int>(shell(ub));
    return clip({0, k, 0, k});
  }

  static i64 shell(i64 h) {
    i64 lo = 0, hi = 1;
    while (hi * hi <= h) hi *= 2;
    while (lo + 1 < hi) {
      const i64 mid = (lo + hi) / 2;
      if (mid * mid <= h) lo = mid; else hi = mid;
    }
    return lo;
  }

 private:
  Box clip(Box b) const {
    return {std::max(b.x0, 0), std::min(b.x1, width_ - 1), std::max(b.y0, 0), std::min(b.y1, height_ - 1)};
  }

  i64 chebyshev_next(i64 h, Box b) const {
    const i64 first = std::max<i64>(shell(h), std::max(b.x0, b.y0));
    const i64 last = std::max(b.x1, b.y1);
    for (i64 k = first; k <= last; ++k) {
      const i64 base = k * k;
      const i64 offset = std::max<i64>(h - base, 0);
      // Top strip: (x, k) with x < k, index base + x.
      if (b.y0 <= k && k <= b.y1) {
        const i64 x = std::max<i64>(b.x0, offset);
        if (x <= std::min<i64>(b.x1, k - 1)) return base + x;
      }
      // Right strip: (k, y) with y <= k, index base + k + y.
      if (b.x0 <= k && k <= b.x1) {
        const i64 y = std::max<i64>(b.y0, offset - k);
        if (y <= std::min<i64>(b.y1, k)) return base + k + y;
      }
    }
    return -1;
  }

  i64 chebyshev_prev(i64 h, Box b) const {
    const i64 first = std::min<i64>(shell(h), std::max(b.x1, b.y1));
    const i64 last = std::max(b.x0, b.y0);
    for (i64 k = first; k >= last; --k) {
      const i64 base = k * k;
      const i64 offset = std::min<i64>(h - base, 2 * k);
      if (b.x0 <= k && k <= b.x1) {
        const i64 y = std::min<i64>(b.y1, std::min<i64>(k, offset - k));
        if (y >= b.y0) return base + k + y;
      }
      if (b.y0 <= k && k <= b.y1) {
        const i64 x = std::min<i64>(b.x1, std::min<i64>(k - 1, offset));
        if (x >= b.x0) return base + x;
      }
    }
    return -1;
  }

  OrderKind kind_;
  int width_;
  int height_;
  int grid_;
};

struct Interval {
  i64 lb;
  i64 ub;
  bool fixed() const { return lb == ub; }
  bool empty() const { return lb > ub; }
};

// Occupancy of the placed squares on a w x h board with 2D prefix sums, so
// that "does a square of size s at (x, y) avoid every placed square" is O(1).
class Occupancy {
 public:
  void reset(int width, int height) {
    width_ = std::max(width, 0);
    height_ = std::max(height, 0);
    grid_.assign(static_cast<std::size_t>(width_) * height_, 0);
    sum_.assign(static_cast<std::size_t>(width_ + 1) * (height_ + 1), 0);
  }

  // Marks the part of the square that lies on the board.
  void place(Cell c, int s) {
    for (int x = std::max(c.x, 0); x < std::min(c.x + s, width_); ++x) {
      for (int y = std::max(c.y, 0); y < std::min(c.y + s, height_); ++y) {
        grid_[static_cast<std::size_t>(x) * height_ + y] = 1;
      }
    }
  }

  void finish() {
    const int w = height_ + 1;
    for (int x = 0; x < width_; ++x) {
      for (int y = 0; y < height_; ++y) {
        sum_[static_cast<std::size_t>(x + 1) * w + (y + 1)] =
            grid_[static_cast<std::size_t>(x) * height_ + y] + sum_[static_cast<std::size_t>(x) * w + (y + 1)] +
            sum_[static_cast<std::size_t>(x + 1) * w + y] - sum_[static_cast<std::size_t>(x) * w + y];
      }
    }
  }

  bool occupied(int x, int y) const { return grid_[static_cast<std::size_t>(x) * height_ + y] != 0; }

  // True when the square lies on the board and covers no occupied cell.
  bool fits(Cell c, int s) const {
    if (c.x < 0 || c.y < 0 || c.x + s > width_ || c.y + s > height_) return false;
    const int w = height_ + 1;
    const int x0 = c.x, y0 = c.y, x1 = c.x + s, y1 = c.y + s;
    const int count = sum_[static_cast<std::size_t>(x1) * w + y1] - sum_[static_cast<std::size_t>(x0) * w + y1] -
                      sum_[static_cast<std::size_t>(x1) * w + y0] + sum_[static_cast<std::size_t>(x0) * w + y0];
    return count == 0;
  }

  int width() const { return width_; }
  int height() const { return height_; }

 private:
  int width_ = 0;
  int height_ = 0;
  std::vector<int> grid_;
  std::vector<int> sum_;
};

// The usable board for an enclosing side bound: min(W, side) x min(H, side).
inline int capped(i64 board, i64 side) { return static_cast<int>(std::max<i64>(0, std::min(board, side))); }

// ---------------------------------------------------------------------------
// Order propagator: positions, coordinates, side.
// ---------------------------------------------------------------------------

// The variables of one order constraint, in the propagator's layout:
// position[0..P), x[0..P), y[0..P), side.
struct OrderState {
  std::vector<Interval> position;
  std::vector<Interval> x;
  std::vector<Interval> y;
  Interval side;
};

// Tightens the bounds in place. Every rule reads only the input bounds:
//
// 1. Placed squares (fixed position, or both coordinates fixed) are drawn
//    on an occupancy grid of min(W, ub(side)) x min(H, ub(side)).
// 2. Channel: a fixed position fixes x and y; fixed x and y fix the
//    position; otherwise x and y are bounded by a box holding all cells of
//    [lb(position), ub(position)].
// 3. Next free position: for every unplaced square, lb(position) rises to
//    the first index whose cell lies in the square's coordinate box, keeps
//    the square on the usable board, and avoids every placed square;
//    ub(position) drops to the last such index. If there is none, the
//    position interval is made empty, which the solver reads as failure.
inline void propagate_order(const Order& order, const std::vector<int>& sizes, OrderState& st, Occupancy& occ) {
  const std::size_t n = sizes.size();
  const OrderState in = st;
  const int width = capped(order.width(), in.side.ub);
  const int height = capped(order.height(), in.side.ub);

  occ.reset(width, height);
  for (std::size_t i = 0; i < n; ++i) {
    Cell c{};
    if (in.position[i].fixed() && in.position[i].lb >= 0 && in.position[i].lb < order.size()) {
      c = order.cell(in.position[i].lb);
    } else if (in.x[i].fixed() && in.y[i].fixed()) {
      c = {static_cast<int>(in.x[i].lb), static_cast<int>(in.y[i].lb)};
    } else {
      continue;
    }
    occ.place(c, sizes[i]);
  }
  occ.finish();

  for (std::size_t i = 0; i < n; ++i) {
    const int s = sizes[i];
    Interval& pos = st.position[i];
    if (in.position[i].fixed()) {
      if (pos.lb < 0 || pos.lb >= order.size()) continue;  // out of range: leave to the solver
      const Cell c = order.cell(pos.lb);
      st.x[i].lb = std::max<i64>(st.x[i].lb, c.x);
      st.x[i].ub = std::min<i64>(st.x[i].ub, c.x);
      st.y[i].lb = std::max<i64>(st.y[i].lb, c.y);
      st.y[i].ub = std::min<i64>(st.y[i].ub, c.y);
      continue;
    }
    if (in.x[i].fixed() && in.y[i].fixed()) {
      const Cell c{static_cast<int>(in.x[i].lb), static_cast<int>(in.y[i].lb)};
      if (!order.on_board(c)) continue;  // out of range: leave to the solver
      const i64 h = order.index(c);
      pos.lb = std::max(pos.lb, h);
      pos.ub = std::min(pos.ub, h);
      continue;
    }

    // Channel from the position range to the coordinates.
    const Box range =
        order.range_box(std::max<i64>(in.position[i].lb, 0), std::min<i64>(in.position[i].ub, order.size() - 1));
    st.x[i].lb = std::max<i64>(st.x[i].lb, range.x0);
    st.x[i].ub = std::min<i64>(st.x[i].ub, range.x1);
    st.y[i].lb = std::max<i64>(st.y[i].lb, range.y0);
    st.y[i].ub = std::min<i64>(st.y[i].ub, range.y1);

    // Next free position in the order.
    const Box box{static_cast<int>(std::max<i64>(in.x[i].lb, 0)), static_cast<int>(std::min<i64>(in.x[i].ub, width - s)),
                  static_cast<int>(std::max<i64>(in.y[i].lb, 0)), static_cast<int>(std::min<i64>(in.y[i].ub, height - s))};
    i64 lo = order.next_in_box(in.position[i].lb, box);
    while (lo >= 0 && lo <= in.position[i].ub && !occ.fits(order.cell(lo), s)) {
      lo = order.next_in_box(lo + 1, box);
    }
    if (lo < 0 || lo > in.position[i].ub) {
      pos.lb = in.position[i].ub + 1;  // no position left: fail
      pos.ub = in.position[i].ub;
      continue;
    }
    i64 hi = order.prev_in_box(in.position[i].ub, box);
    while (hi > lo && !occ.fits(order.cell(hi), s)) hi = order.prev_in_box(hi - 1, box);
    pos.lb = std::max(pos.lb, lo);
    pos.ub = std::min(pos.ub, hi);
  }
}

// ---------------------------------------------------------------------------
// Hall test shared by the wasted-space bounds.
// ---------------------------------------------------------------------------

// supply[c]: number of cells that only squares of size <= c can cover
// (c is capped at the largest unplaced size); demand[s]: area of unplaced
// squares of size s. Every unplaced square of size >= h needs cells whose
// capacity is >= h, so for every h the suffix sums must satisfy
// demand(>= h) <= supply(>= h).
inline bool hall_ok(const std::vector<i64>& supply, const std::vector<i64>& demand, int largest) {
  i64 have = 0, need = 0;
  for (int h = largest; h >= 1; --h) {
    have += supply[static_cast<std::size_t>(h)];
    need += demand[static_cast<std::size_t>(h)];
    if (need > have) return false;
  }
  return true;
}

// ---------------------------------------------------------------------------
// 2D wasted-space bound (Korf 2003; Huang and Korf 2013, Section 3.5.1).
// ---------------------------------------------------------------------------

// Whether the unplaced squares can still fit, by area, into the empty cells
// of a w x h board around the placed squares. An empty cell can only be
// covered by a square no larger than the shorter of its maximal vertical and
// horizontal empty runs (its capacity). Returns false when some placed
// square leaves the board.
inline bool waste_feasible(int width, int height, const std::vector<int>& sizes, const std::vector<Cell>& corner,
                           const std::vector<char>& placed, Occupancy& occ, std::vector<int>& capacity) {
  const std::size_t n = sizes.size();
  int largest = 0;
  for (std::size_t i = 0; i < n; ++i) {
    if (placed[i]) {
      const Cell c = corner[i];
      if (c.x < 0 || c.y < 0 || c.x + sizes[i] > width || c.y + sizes[i] > height) return false;
    } else {
      largest = std::max(largest, sizes[i]);
    }
  }
  if (largest == 0) return true;
  if (width <= 0 || height <= 0) return false;

  occ.reset(width, height);
  for (std::size_t i = 0; i < n; ++i) {
    if (placed[i]) occ.place(corner[i], sizes[i]);
  }

  // capacity[x * height + y]: vertical run length first, then the minimum
  // with the horizontal one.
  capacity.assign(static_cast<std::size_t>(width) * height, 0);
  for (int x = 0; x < width; ++x) {
    int y = 0;
    while (y < height) {
      if (occ.occupied(x, y)) {
        ++y;
        continue;
      }
      int end = y;
      while (end < height && !occ.occupied(x, end)) ++end;
      for (int k = y; k < end; ++k) capacity[static_cast<std::size_t>(x) * height + k] = end - y;
      y = end;
    }
  }
  std::vector<i64> supply(static_cast<std::size_t>(largest) + 2, 0);
  for (int y = 0; y < height; ++y) {
    int x = 0;
    while (x < width) {
      if (occ.occupied(x, y)) {
        ++x;
        continue;
      }
      int end = x;
      while (end < width && !occ.occupied(end, y)) ++end;
      for (int k = x; k < end; ++k) {
        const int cap = std::min({capacity[static_cast<std::size_t>(k) * height + y], end - x, largest});
        ++supply[static_cast<std::size_t>(cap)];
      }
      x = end;
    }
  }
  std::vector<i64> demand(static_cast<std::size_t>(largest) + 2, 0);
  for (std::size_t i = 0; i < n; ++i) {
    if (!placed[i]) demand[static_cast<std::size_t>(sizes[i])] += i64{sizes[i]} * sizes[i];
  }
  return hall_ok(supply, demand, largest);
}

// ---------------------------------------------------------------------------
// 1D wasted-space bound on one axis (the strip relaxation of Huang and Korf
// 2013 for the x-first search).
// ---------------------------------------------------------------------------

// Squares with a fixed coordinate on this axis occupy known strips (columns
// for x). A strip of the w strips has room = length - load, where length is
// the board extent along the other axis and load the total size of the
// fixed squares crossing it. An unfixed square of size s takes s cells in
// each of s consecutive strips, each with room >= s. So a strip can serve
// squares of size >= t only if it lies in a run of >= t consecutive strips
// with room >= t, and then at most `room` of its cells. For every t the
// unfixed squares of size >= t must fit, by area, into the cells so
// available. Returns false when a fixed square leaves the board or a strip
// is overloaded.
inline bool strip_feasible(int width, int length, const std::vector<int>& sizes, const std::vector<i64>& coord,
                           const std::vector<char>& fixed, std::vector<i64>& room) {
  const std::size_t n = sizes.size();
  int largest = 0;
  for (std::size_t i = 0; i < n; ++i) {
    if (fixed[i]) {
      if (coord[i] < 0 || coord[i] + sizes[i] > width || sizes[i] > length) return false;
    } else {
      largest = std::max(largest, sizes[i]);
    }
  }
  if (width <= 0 || length <= 0) return largest == 0;
  room.assign(static_cast<std::size_t>(width) + 1, 0);
  // Difference array of loads.
  for (std::size_t i = 0; i < n; ++i) {
    if (!fixed[i]) continue;
    room[static_cast<std::size_t>(coord[i])] += sizes[i];
    room[static_cast<std::size_t>(coord[i] + sizes[i])] -= sizes[i];
  }
  i64 load = 0;
  for (int c = 0; c < width; ++c) {
    load += room[static_cast<std::size_t>(c)];
    room[static_cast<std::size_t>(c)] = length - load;
    if (room[static_cast<std::size_t>(c)] < 0) return false;
  }
  room.pop_back();
  if (largest == 0) return true;
  // For each t, supply(t) = sum of room over strips in runs (room >= t) of
  // length >= t; demand(t) = area of unfixed squares of size >= t. Both are
  // non-increasing in t; check every t that some unfixed size reaches.
  std::vector<i64> demand(static_cast<std::size_t>(largest) + 2, 0);
  for (std::size_t i = 0; i < n; ++i) {
    if (!fixed[i]) demand[static_cast<std::size_t>(sizes[i])] += i64{sizes[i]} * sizes[i];
  }
  i64 need = 0;
  for (int t = largest; t >= 1; --t) {
    need += demand[static_cast<std::size_t>(t)];
    if (demand[static_cast<std::size_t>(t)] == 0 && t != 1) continue;  // need unchanged; supply only grows as t falls
    i64 have = 0;
    int c = 0;
    while (c < width) {
      if (room[static_cast<std::size_t>(c)] < t) {
        ++c;
        continue;
      }
      int end = c;
      i64 sum = 0;
      while (end < width && room[static_cast<std::size_t>(end)] >= t) sum += room[static_cast<std::size_t>(end++)];
      if (end - c >= t) have += sum;
      c = end;
    }
    if (need > have) return false;
  }
  return true;
}

// ---------------------------------------------------------------------------
// Side bounds from the waste tests.
// ---------------------------------------------------------------------------

// The variables of one waste constraint: x[0..P), y[0..P), side.
struct WasteState {
  std::vector<Interval> x;
  std::vector<Interval> y;
  Interval side;
};

enum class WasteKind { Area2D, Strip1D };

struct WasteScratch {
  Occupancy occ;
  std::vector<int> capacity;
  std::vector<i64> room;
};

// Whether a side S passes the test for the current fixings.
inline bool waste_side_ok(WasteKind kind, int board_w, int board_h, i64 s, const std::vector<int>& sizes,
                          const WasteState& st, WasteScratch& scr) {
  const int width = capped(board_w, s), height = capped(board_h, s);
  const std::size_t n = sizes.size();
  if (kind == WasteKind::Area2D) {
    std::vector<Cell> corner(n, Cell{0, 0});
    std::vector<char> placed(n, 0);
    for (std::size_t i = 0; i < n; ++i) {
      if (st.x[i].fixed() && st.y[i].fixed()) {
        placed[i] = 1;
        corner[i] = {static_cast<int>(st.x[i].lb), static_cast<int>(st.y[i].lb)};
      }
    }
    return waste_feasible(width, height, sizes, corner, placed, scr.occ, scr.capacity);
  }
  std::vector<i64> coord(n, 0);
  std::vector<char> fixed(n, 0);
  for (std::size_t i = 0; i < n; ++i) {
    fixed[i] = st.x[i].fixed();
    coord[i] = st.x[i].lb;
  }
  if (!strip_feasible(width, height, sizes, coord, fixed, scr.room)) return false;
  for (std::size_t i = 0; i < n; ++i) {
    fixed[i] = st.y[i].fixed();
    coord[i] = st.y[i].lb;
  }
  return strip_feasible(height, width, sizes, coord, fixed, scr.room);
}

// Raises lb(side) to the smallest side in [lb, ub] that passes the test
// (both tests are monotone in the side), or empties side when none does.
inline void propagate_waste(WasteKind kind, int board_w, int board_h, const std::vector<int>& sizes, WasteState& st,
                            WasteScratch& scr) {
  const i64 lb = st.side.lb, ub = st.side.ub;
  if (lb > ub) return;
  const auto ok = [&](i64 s) { return waste_side_ok(kind, board_w, board_h, s, sizes, st, scr); };
  if (ok(lb)) return;
  if (!ok(ub)) {
    st.side.lb = ub + 1;
    return;
  }
  i64 bad = lb, good = ub;  // ok(bad) false, ok(good) true
  while (bad + 1 < good) {
    const i64 mid = bad + (good - bad) / 2;
    if (ok(mid)) good = mid; else bad = mid;
  }
  st.side.lb = good;
}

}  // namespace packing
