// A general LP-relaxation bounds propagator backed by HiGHS: the core of
// liblp_relax. It generalises lp-relaxation/blackboxes/lp_core.hpp (lp_bb),
// whose safety argument it keeps, to the LP that the MiniZinc compiler
// extracts from a linearised model:
//
//   - columns are either linked (the LP copy of a CP variable that the
//     blackbox receives) or internal (auxiliary variables of the
//     linearisation, which the blackbox never sees);
//   - columns may be continuous and may have infinite static bounds;
//   - the objective is sparse, has an integer offset, and is usually a
//     single column defined by an equality row;
//   - the sense may be "sat": no objective, only infeasibility pruning.
//
// The blackbox's integer variables are [z, v_1, ..., v_L], as [lb, ub] pairs
// (../../common/blackbox/bounds.hpp). z is the CP objective variable (a dummy
// fixed to 0 for sat) and v_i is the CP variable of the LP column links[i].
// README.md lists the fifteen arguments of fzn_init.
//
// Init. parse_data reads and checks the arguments, then presolves once on
// the static data:
//   1. objective substitution: while the objective is a single column x_k
//      and some equality row has coefficient +-1 on x_k, replace x_k by that
//      row's expression in the objective and in every other row, and drop
//      the row and the column (exact, since the coefficient is +-1);
//   2. bound inference (FBBT) for the columns with an infinite static bound,
//      rounding inward for integer columns and outward for continuous ones.
// Both steps keep every point of the original problem (substitution drops
// the column's bounds, a relaxation), so pruning against the presolved LP is
// pruning against the original one.
//
// Each call builds the box (static bounds, intersected with the CP bounds
// for linked columns), solves the LP and, as lp_bb does, fails on an exactly
// checked Farkas certificate, caps z by the exactly evaluated dual bound
// (plus the offset) and, with rcf, tightens the linked columns against the
// incumbent bound of z. A dual bound needs a finite bound on every side its
// reduced costs select. When the rounded duals select an infinite side, the
// library retries once with the duals reconstructed as small-denominator
// rationals (an exact dual makes the reduced cost of a basic unbounded
// column exactly zero). If that fails too, the call changes nothing (a skip).
#pragma once

#include <Highs.h>

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "../../common/blackbox/bounds.hpp"

namespace lprelax {

using i64 = std::int64_t;
using i128 = __int128;

// Infinite static bounds. Every finite datum (bound, coefficient, rhs,
// objective coefficient, offset) has magnitude at most kLimit, so it is
// exact as a double and the sentinels are never confused with data.
constexpr i64 kPosInf = std::numeric_limits<i64>::max();
constexpr i64 kNegInf = std::numeric_limits<i64>::min();
constexpr i64 kLimit = i64{1} << 53;
inline bool finite(i64 v) { return v != kPosInf && v != kNegInf; }

enum class Start { kCold, kWarm };
enum class Sense { kMax, kMin, kSat };

struct Options {
  bool rcf = true;  // reduced-cost fixing on top of the bound
  Start start = Start::kWarm;
  bool reuse = true;  // keep one Highs object and clear it between calls
  int scale_bits = 20;  // dyadic rounding of the duals: Y = round(y * 2^k)
  bool presolve = false;  // HiGHS presolve
  // Adaptive back-off: after an LP solve that changes nothing, skip the next
  // k calls, with k doubling per unproductive solve up to adapt_cap and
  // reset by a productive one. 0 solves the LP on every call.
  long long adapt_cap = 0;
};

using Entry = std::pair<int, i64>;  // (column, coefficient)

struct Data {
  Options options;
  Sense sense = Sense::kMax;
  bool maximise = true;  // false only for min; sat is treated as max
  // The LP after presolve, as an internal maximisation of c.x + offset.
  int n = 0;
  int m = 0;
  std::vector<i64> c;
  i64 offset = 0;
  std::vector<char> kind;  // 'I' or 'C'
  std::vector<i64> lo, hi;  // static bounds after presolve (kNegInf, kPosInf)
  std::vector<char> row_sense;  // 'L', 'G' or 'E'
  std::vector<i64> rhs;
  std::vector<int> row_start;  // CSR, m + 1 entries
  std::vector<int> col_index;  // 0-based
  std::vector<i64> coef;
  std::vector<int> link_col;  // per link: its LP column, or -1 when substituted away
  std::vector<int> col_link;  // per LP column: its link, or -1 when internal
  std::vector<int> orig_col;  // per LP column: its 0-based column in the arguments
  bool static_infeasible = false;  // FBBT proved that no point exists
  // What presolve did, for LP_RELAX_VERBOSE and the tests.
  int input_columns = 0;
  int input_rows = 0;
  int substitutions = 0;
  int fbbt_bounds = 0;  // infinite static sides that FBBT made finite
  int unbounded_columns = 0;  // columns left with an infinite side
  HighsLp lp;  // template, with the static bounds
  HighsBasis root_basis;
  bool has_root_basis = false;

  std::size_t links() const { return link_col.size(); }
  // The variables of a call, by position: z, then v_1, ..., v_L.
  std::size_t variables() const { return links() + 1; }
  std::size_t link_var(int i) const { return 1 + static_cast<std::size_t>(i); }
};

// --------------------------------------------------------------------------
// Exact arithmetic

inline bool mul(i128 a, i128 b, i128& r) { return !__builtin_mul_overflow(a, b, &r); }
inline bool add(i128 a, i128 b, i128& r) { return !__builtin_add_overflow(a, b, &r); }

inline i128 floor_div(i128 a, i128 b) {  // b > 0
  i128 q = a / b;
  if ((a % b != 0) && (a < 0)) --q;
  return q;
}
inline i128 ceil_div(i128 a, i128 b) {  // b > 0
  i128 q = a / b;
  if ((a % b != 0) && (a > 0)) ++q;
  return q;
}
inline bool within_limit(i128 v) { return v >= -i128{kLimit} && v <= i128{kLimit}; }

// --------------------------------------------------------------------------
// Parsing. Every malformed argument throws std::invalid_argument; fzn_init
// prints "lp_relax: <message>".

[[noreturn]] inline void bad(const std::string& msg) { throw std::invalid_argument(msg); }

// Splits on commas; the empty string has no tokens.
inline std::vector<std::string> split(const std::string& s, char sep = ',') {
  std::vector<std::string> out;
  if (s.empty()) return out;
  std::size_t start = 0;
  while (true) {
    std::size_t p = s.find(sep, start);
    out.push_back(s.substr(start, p == std::string::npos ? std::string::npos : p - start));
    if (p == std::string::npos) break;
    start = p + 1;
  }
  return out;
}

inline i64 parse_int(const std::string& tok, const char* what) {
  if (tok.empty()) bad(std::string(what) + ": empty entry");
  errno = 0;
  char* end = nullptr;
  long long v = std::strtoll(tok.c_str(), &end, 10);
  if (end == tok.c_str() || *end != '\0' || errno == ERANGE || std::isspace(static_cast<unsigned char>(tok[0])))
    bad(std::string(what) + ": bad integer '" + tok + "'");
  return v;
}

inline i64 parse_datum(const std::string& tok, const char* what) {
  i64 v = parse_int(tok, what);
  if (v > kLimit || v < -kLimit) bad(std::string(what) + ": magnitude above 2^53: " + tok);
  return v;
}

inline std::vector<i64> parse_data_list(const std::string& s, const char* what) {
  std::vector<i64> v;
  for (const auto& tok : split(s)) v.push_back(parse_datum(tok, what));
  return v;
}

inline Options parse_options(const std::string& s) {
  Options o;
  for (const auto& tok : split(s)) {
    if (tok.empty()) continue;
    if (tok == "rcf") o.rcf = true;
    else if (tok == "bound") o.rcf = false;
    else if (tok == "warm") o.start = Start::kWarm;
    else if (tok == "cold") o.start = Start::kCold;
    else if (tok == "reuse") o.reuse = true;
    else if (tok == "fresh") o.reuse = false;
    else if (tok == "presolve") o.presolve = true;
    else if (tok.rfind("scale=", 0) == 0) o.scale_bits = static_cast<int>(parse_int(tok.substr(6), "scale"));
    else if (tok == "adapt") o.adapt_cap = 1024;
    else if (tok.rfind("adapt=", 0) == 0) o.adapt_cap = parse_int(tok.substr(6), "adapt");
    else bad("unknown option '" + tok + "'");
  }
  if (o.scale_bits < 0 || o.scale_bits > 40) bad("scale out of range");
  if (o.adapt_cap < 0 || o.adapt_cap > (i64{1} << 30)) bad("adapt out of range");
  return o;
}

inline void configure(Highs& h, const Options& o) {
  h.setOptionValue("output_flag", false);
  h.setOptionValue("threads", 1);
  // std::string, not a literal: a const char* would pick the bool overload.
  h.setOptionValue("solver", std::string("simplex"));
  h.setOptionValue("presolve", std::string(o.presolve ? "on" : "off"));
  h.setOptionValue("random_seed", 0);
}

// --------------------------------------------------------------------------
// Presolve

struct Row {
  char sense;
  i64 rhs;
  std::vector<Entry> e;  // sorted by column, no zeros, no duplicates
  bool alive = true;
};

inline i64 coefficient(const Row& r, int k) {
  auto it = std::lower_bound(r.e.begin(), r.e.end(), Entry{k, kNegInf});
  return it != r.e.end() && it->first == k ? it->second : 0;
}

// out = x + factor * y, both without column skip, merged by column and
// without zeros. False when a coefficient leaves [-kLimit, kLimit].
inline bool combine(const std::vector<Entry>& x, i64 factor, const std::vector<Entry>& y, int skip,
                    std::vector<Entry>& out) {
  out.clear();
  std::size_t p = 0, q = 0;
  while (p < x.size() || q < y.size()) {
    int jx = p < x.size() ? x[p].first : std::numeric_limits<int>::max();
    int jy = q < y.size() ? y[q].first : std::numeric_limits<int>::max();
    int j = std::min(jx, jy);
    i128 v = 0;
    if (jx == j) v += x[p++].second;
    if (jy == j) {
      i128 t;
      if (!mul(factor, y[q++].second, t) || !add(v, t, v)) return false;
    }
    if (j == skip || v == 0) continue;
    if (!within_limit(v)) return false;
    out.emplace_back(j, static_cast<i64>(v));
  }
  return true;
}

// One substitution of the single objective column, through the shortest
// equality row with coefficient +-1 on it. False when none applies.
inline bool substitute_objective(std::vector<Row>& rows, std::vector<i64>& c, i64& offset,
                                 std::vector<char>& alive_col, const std::vector<i64>& lo,
                                 const std::vector<i64>& hi) {
  int k = -1, nonzeros = 0;
  for (std::size_t j = 0; j < c.size(); ++j)
    if (c[j] != 0) { k = static_cast<int>(j); ++nonzeros; }
  if (nonzeros != 1) return false;
  // Candidate rows, shortest first (ties by index).
  std::vector<int> cand;
  for (std::size_t r = 0; r < rows.size(); ++r) {
    if (!rows[r].alive || rows[r].sense != 'E') continue;
    i64 a = coefficient(rows[r], k);
    if (a == 1 || a == -1) cand.push_back(static_cast<int>(r));
  }
  std::stable_sort(cand.begin(), cand.end(),
                   [&](int a, int b) { return rows[a].e.size() < rows[b].e.size(); });
  for (int r : cand) {
    const Row& def = rows[r];
    const i64 s = coefficient(def, k);  // +-1, so x_k = s (b_r - sum_{j != k} a_rj x_j)
    // Objective: c_k x_k = c_k s b_r - sum_j c_k s a_rj x_j.
    const i64 ck = c[k];
    std::vector<i64> c2 = c;
    c2[k] = 0;
    i128 off;
    bool ok = true;
#ifdef LPRELAX_MUTANT_SUBST_OFFSET  // mutation test: the offset with the wrong sign
    ok = mul(-i128{ck} * s, def.rhs, off) && add(off, offset, off) && within_limit(off);
#else
    ok = mul(i128{ck} * s, def.rhs, off) && add(off, offset, off) && within_limit(off);
#endif
    for (const auto& [j, a] : def.e) {
      if (!ok) break;
      if (j == k) continue;
      i128 v = c2[j] - i128{ck} * s * a;  // |ck|, |a| <= 2^53: fits in i128
      ok = within_limit(v);
      if (ok) c2[j] = static_cast<i64>(v);
    }
    if (!ok) continue;
    // Every other row with x_k: a_ik x_k = a_ik s b_r - sum_j a_ik s a_rj x_j.
    std::vector<std::pair<int, Row>> updated;
    for (std::size_t i = 0; i < rows.size() && ok; ++i) {
      if (static_cast<int>(i) == r || !rows[i].alive) continue;
      const i64 aik = coefficient(rows[i], k);
      if (aik == 0) continue;
      Row nr = rows[i];
      const i64 factor = -aik * s;  // |aik| <= 2^53
      ok = combine(rows[i].e, factor, def.e, k, nr.e);
      i128 t, rhs;
      ok = ok && mul(i128{factor}, def.rhs, t) && add(rows[i].rhs, t, rhs) && within_limit(rhs);
      if (ok) nr.rhs = static_cast<i64>(rhs);
      updated.emplace_back(static_cast<int>(i), std::move(nr));
    }
    if (!ok) continue;
    // The static bounds of x_k become rows on E = sum_{j != k} a_rj x_j,
    // unless the bounds of the other columns already imply them: with
    // x_k = s (b_r - E), lo_k <= x_k <= hi_k reads E <= b_r - lo_k and
    // E >= b_r - hi_k for s = 1, and E >= lo_k + b_r and E <= hi_k + b_r for
    // s = -1. A bound whose row would overflow is dropped (a relaxation).
    std::vector<Entry> expr;
    for (const auto& [j, a] : def.e)
      if (j != k) expr.emplace_back(j, a);
    // Interval of E over the static bounds; ok_min/ok_max say it is finite.
    i128 emin = 0, emax = 0;
    bool ok_min = true, ok_max = true;
    for (const auto& [j, a] : expr) {
      const i64 for_min = a > 0 ? lo[j] : hi[j], for_max = a > 0 ? hi[j] : lo[j];
      if (finite(for_min)) emin += i128{a} * for_min; else ok_min = false;
      if (finite(for_max)) emax += i128{a} * for_max; else ok_max = false;
    }
    const i128 b = def.rhs;
    std::vector<Row> bound_rows;
    auto add_bound = [&](char sense, i128 rhs) {
      if (within_limit(rhs)) bound_rows.push_back(Row{sense, static_cast<i64>(rhs), expr, true});
    };
    if (finite(lo[k])) {  // E <= b - lo (s = 1) or E >= lo + b (s = -1)
      if (s == 1 && !(ok_max && emax <= b - lo[k])) add_bound('L', b - lo[k]);
      if (s == -1 && !(ok_min && emin >= lo[k] + b)) add_bound('G', lo[k] + b);
    }
    if (finite(hi[k])) {  // E >= b - hi (s = 1) or E <= hi + b (s = -1)
      if (s == 1 && !(ok_min && emin >= b - hi[k])) add_bound('G', b - hi[k]);
      if (s == -1 && !(ok_max && emax <= hi[k] + b)) add_bound('L', hi[k] + b);
    }
    for (auto& [i, nr] : updated) rows[i] = std::move(nr);
    rows[r].alive = false;
    for (auto& br : bound_rows) rows.push_back(std::move(br));
    c = std::move(c2);
    offset = static_cast<i64>(off);
    alive_col[k] = 0;
    return true;
  }
  return false;
}

// Rounds num / den (den > 0) to an integer bound: an upper bound rounds down
// for an integer column and up for a continuous one; a lower bound the
// other way. Each keeps every point of the column's kind.
inline i128 round_bound(i128 num, i128 den, bool upper, bool integer) {
#ifdef LPRELAX_MUTANT_FBBT_INWARD  // mutation test: continuous columns rounded inward
  integer = true;
#endif
  if (upper) return integer ? floor_div(num, den) : ceil_div(num, den);
  return integer ? ceil_div(num, den) : floor_div(num, den);
}

// Interval propagation over the rows, writing only the sides that are
// infinite in the data (may_lo, may_hi). Exact; a row whose activity would
// overflow is skipped. Returns false when a column's bounds cross, which
// proves that no point exists.
inline bool fbbt(const std::vector<Row>& rows, const std::vector<char>& alive_col,
                 const std::vector<char>& kind, std::vector<i64>& lo, std::vector<i64>& hi,
                 const std::vector<char>& may_lo, const std::vector<char>& may_hi, int& written) {
  constexpr int kRounds = 20;
  bool any_target = false;
  for (std::size_t j = 0; j < lo.size(); ++j) any_target |= alive_col[j] && (may_lo[j] || may_hi[j]);
  if (!any_target) return true;
  for (int round = 0; round < kRounds; ++round) {
    bool changed = false;
    for (const Row& row : rows) {
      if (!row.alive) continue;
      // The row as sign * (a.x) <= sign * b, for each direction it imposes.
      for (int sign : {1, -1}) {
        if (sign == 1 && row.sense == 'G') continue;
        if (sign == -1 && row.sense == 'L') continue;
        // Minimum activity of sign * a.x over the current bounds.
        i128 minact = 0;
        int ninf = 0, inf_col = -1;
        bool ok = true;
        for (const auto& [j, a0] : row.e) {
          const i128 a = i128{a0} * sign;
          const i64 side = a > 0 ? lo[j] : hi[j];
          if (!finite(side)) { ++ninf; inf_col = j; continue; }
          i128 t;
          ok = ok && mul(a, side, t) && add(minact, t, minact);
        }
        if (!ok || ninf > 1) continue;
        const i128 b = i128{row.rhs} * sign;
        for (const auto& [j, a0] : row.e) {
          if (!may_lo[j] && !may_hi[j]) continue;
          const i128 a = i128{a0} * sign;
          i128 rest = minact;  // minimum activity of the other entries
          if (ninf == 1) {
            if (j != inf_col) continue;
          } else {
            const i64 side = a > 0 ? lo[j] : hi[j];
            rest -= a * side;
          }
          const i128 residual = b - rest;  // a x_j <= residual
          const bool integer = kind[j] == 'I';
          // Every bound written is valid for every point, so a new bound
          // beyond the opposite one proves that no point exists.
          if (a > 0) {
            if (!may_hi[j]) continue;
            const i128 v = round_bound(residual, a, true, integer);
            if (finite(lo[j]) && v < lo[j]) return false;
            if (v < hi[j] && within_limit(v)) {
              if (!finite(hi[j])) ++written;
              hi[j] = static_cast<i64>(v);
              changed = true;
            }
          } else {
            if (!may_lo[j]) continue;
            const i128 v = round_bound(-residual, -a, false, integer);
            if (finite(hi[j]) && v > hi[j]) return false;
            if (v > lo[j] && within_limit(v)) {
              if (!finite(lo[j])) ++written;
              lo[j] = static_cast<i64>(v);
              changed = true;
            }
          }
        }
      }
    }
    if (!changed) break;
  }
  return true;
}

// --------------------------------------------------------------------------
// The arguments (README.md, "Arguments"):
//   0 "lp_relax/1"  1 options  2 sense  3 N  4 lb  5 ub  6 kinds  7 objective
//   8 offset  9 row senses  10 rhs  11 row starts  12 row columns
//   13 row coefficients  14 links
inline std::shared_ptr<Data> parse_data(const char** args, std::size_t nargs) {
  if (nargs != 15) bad("expected 15 arguments, got " + std::to_string(nargs));
  for (std::size_t i = 0; i < nargs; ++i)
    if (args[i] == nullptr) bad("argument " + std::to_string(i) + " is null");
  if (std::string(args[0]) != "lp_relax/1") bad("unknown format '" + std::string(args[0]) + "'");
  auto d = std::make_shared<Data>();
  d->options = parse_options(args[1]);
  const std::string sense = args[2];
  if (sense == "max") d->sense = Sense::kMax;
  else if (sense == "min") d->sense = Sense::kMin;
  else if (sense == "sat") d->sense = Sense::kSat;
  else bad("sense must be max, min or sat");
  d->maximise = d->sense != Sense::kMin;
  const i64 n64 = parse_int(args[3], "N");
  if (n64 < 1 || n64 > (i64{1} << 30)) bad("N out of range");
  const int N = static_cast<int>(n64);

  // Column bounds and kinds.
  std::vector<i64> lo, hi;
  for (const auto& tok : split(args[4])) lo.push_back(tok == "-inf" ? kNegInf : parse_datum(tok, "lower bound"));
  for (const auto& tok : split(args[5])) hi.push_back(tok == "inf" ? kPosInf : parse_datum(tok, "upper bound"));
  if (lo.size() != static_cast<std::size_t>(N) || hi.size() != static_cast<std::size_t>(N))
    bad("expected N column bounds");
  const std::string kinds = args[6];
  if (kinds.size() != static_cast<std::size_t>(N)) bad("expected N column kinds");
  std::vector<char> kind(kinds.begin(), kinds.end());
  for (int j = 0; j < N; ++j) {
    if (kind[j] != 'I' && kind[j] != 'C') bad("column kind must be I or C");
    if (finite(lo[j]) && finite(hi[j]) && lo[j] > hi[j])
      bad("column " + std::to_string(j + 1) + " has lower bound above upper bound");
  }

  // Objective, in the model's sense (negated below for min).
  std::vector<i64> c(N, 0);
  for (const auto& tok : split(args[7])) {
    auto parts = split(tok, ':');
    if (parts.size() != 2) bad("objective entry must be j:c, got '" + tok + "'");
    const i64 j = parse_int(parts[0], "objective column");
    if (j < 1 || j > N) bad("objective column out of range");
    const i128 v = i128{c[j - 1]} + parse_datum(parts[1], "objective coefficient");
    if (!within_limit(v)) bad("objective coefficient above 2^53");
    c[j - 1] = static_cast<i64>(v);
  }
  i64 offset = parse_datum(args[8], "offset");
  if (d->sense == Sense::kSat) {
    for (auto v : c) if (v != 0) bad("sat takes no objective");
    if (offset != 0) bad("sat takes no offset");
  }

  // Rows.
  const std::string senses = args[9];
  for (char s : senses)
    if (s != 'L' && s != 'G' && s != 'E') bad("row sense must be L, G or E");
  const std::size_t M = senses.size();
  const auto rhs = parse_data_list(args[10], "rhs");
  std::vector<i64> starts;
  for (const auto& tok : split(args[11])) starts.push_back(parse_int(tok, "row start"));
  std::vector<i64> cols;
  for (const auto& tok : split(args[12])) cols.push_back(parse_int(tok, "row column"));
  const auto coefs = parse_data_list(args[13], "row coefficient");
  if (rhs.size() != M) bad("expected M right-hand sides");
  if (starts.size() != M + 1) bad("expected M + 1 row starts");
  if (cols.size() != coefs.size()) bad("row columns and coefficients differ in length");
  if (starts.front() != 0 || starts.back() != static_cast<i64>(cols.size())) bad("row starts do not span the entries");
  for (std::size_t i = 0; i < M; ++i)
    if (starts[i] > starts[i + 1]) bad("row starts not monotone");
  std::vector<Row> rows(M);
  for (std::size_t i = 0; i < M; ++i) {
    rows[i].sense = senses[i];
    rows[i].rhs = rhs[i];
    std::vector<Entry> e;
    for (i64 p = starts[i]; p < starts[i + 1]; ++p) {
      if (cols[p] < 1 || cols[p] > N) bad("row column out of range");
      e.emplace_back(static_cast<int>(cols[p] - 1), coefs[p]);
    }
    std::stable_sort(e.begin(), e.end(), [](const Entry& a, const Entry& b) { return a.first < b.first; });
    // Merge duplicate columns and drop zeros: substitution needs the total
    // coefficient of a column in a row.
    for (const auto& [j, a] : e) {
      if (!rows[i].e.empty() && rows[i].e.back().first == j) {
        const i128 v = i128{rows[i].e.back().second} + a;
        if (!within_limit(v)) bad("row coefficient above 2^53");
        rows[i].e.back().second = static_cast<i64>(v);
      } else {
        rows[i].e.emplace_back(j, a);
      }
    }
    rows[i].e.erase(std::remove_if(rows[i].e.begin(), rows[i].e.end(), [](const Entry& x) { return x.second == 0; }),
                    rows[i].e.end());
  }

  // Links.
  std::vector<int> link_orig;
  std::vector<int> linked(N, -1);
  for (const auto& tok : split(args[14])) {
    const i64 j = parse_int(tok, "link");
    if (j < 1 || j > N) bad("link column out of range");
    if (linked[j - 1] >= 0) bad("column " + std::to_string(j) + " linked twice");
    if (kind[j - 1] != 'I') bad("linked column " + std::to_string(j) + " is not integer");
    linked[j - 1] = static_cast<int>(link_orig.size());
    link_orig.push_back(static_cast<int>(j - 1));
  }
  d->input_columns = N;
  d->input_rows = static_cast<int>(M);

  // Presolve 1: objective substitution, repeated while it applies.
  std::vector<char> alive_col(N, 1);
  if (d->sense != Sense::kSat)
    while (substitute_objective(rows, c, offset, alive_col, lo, hi)) ++d->substitutions;

  // Presolve 2: bound inference for the columns with an infinite static side.
  std::vector<char> may_lo(N), may_hi(N);
  for (int j = 0; j < N; ++j) {
    may_lo[j] = alive_col[j] && !finite(lo[j]);
    may_hi[j] = alive_col[j] && !finite(hi[j]);
  }
  if (!fbbt(rows, alive_col, kind, lo, hi, may_lo, may_hi, d->fbbt_bounds)) d->static_infeasible = true;

  // The presolved LP, columns renumbered.
  if (d->sense == Sense::kMin) {
    for (auto& v : c) v = -v;
    offset = -offset;
  }
  std::vector<int> new_index(N, -1);
  for (int j = 0; j < N; ++j) {
    if (!alive_col[j]) continue;
    new_index[j] = d->n++;
    d->orig_col.push_back(j);
    d->c.push_back(c[j]);
    d->kind.push_back(kind[j]);
    d->lo.push_back(lo[j]);
    d->hi.push_back(hi[j]);
    d->col_link.push_back(linked[j]);
    if (!finite(lo[j]) || !finite(hi[j])) ++d->unbounded_columns;
  }
  d->offset = offset;
  for (int j : link_orig) d->link_col.push_back(new_index[j]);
  d->row_start.push_back(0);
  for (const Row& r : rows) {
    if (!r.alive) continue;
    d->row_sense.push_back(r.sense);
    d->rhs.push_back(r.rhs);
    for (const auto& [j, a] : r.e) {
      d->col_index.push_back(new_index[j]);
      d->coef.push_back(a);
    }
    d->row_start.push_back(static_cast<int>(d->col_index.size()));
    ++d->m;
  }

  // HiGHS model template: maximise c.x over the rows, static bounds.
  const std::size_t n = static_cast<std::size_t>(d->n), m = static_cast<std::size_t>(d->m);
  HighsLp& lp = d->lp;
  lp.num_col_ = d->n;
  lp.num_row_ = d->m;
  lp.sense_ = ObjSense::kMaximize;
  lp.offset_ = 0;
  for (std::size_t j = 0; j < n; ++j) {
    lp.col_cost_.push_back(static_cast<double>(d->c[j]));
    lp.col_lower_.push_back(finite(d->lo[j]) ? static_cast<double>(d->lo[j]) : -kHighsInf);
    lp.col_upper_.push_back(finite(d->hi[j]) ? static_cast<double>(d->hi[j]) : kHighsInf);
  }
  for (std::size_t i = 0; i < m; ++i) {
    double b = static_cast<double>(d->rhs[i]);
    lp.row_lower_.push_back(d->row_sense[i] == 'L' ? -kHighsInf : b);
    lp.row_upper_.push_back(d->row_sense[i] == 'G' ? kHighsInf : b);
  }
  // Column-wise copy of the CSR rows, as lp_bb builds it.
  lp.a_matrix_.format_ = MatrixFormat::kColwise;
  lp.a_matrix_.num_col_ = d->n;
  lp.a_matrix_.num_row_ = d->m;
  std::vector<HighsInt> count(n + 1, 0);
  for (auto col : d->col_index) ++count[col + 1];
  for (std::size_t j = 0; j < n; ++j) count[j + 1] += count[j];
  lp.a_matrix_.start_ = count;
  lp.a_matrix_.index_.assign(d->coef.size(), 0);
  lp.a_matrix_.value_.assign(d->coef.size(), 0.0);
  for (std::size_t i = 0; i < m; ++i)
    for (int p = d->row_start[i]; p < d->row_start[i + 1]; ++p) {
      HighsInt q = count[d->col_index[p]]++;
      lp.a_matrix_.index_[q] = static_cast<HighsInt>(i);
      lp.a_matrix_.value_[q] = static_cast<double>(d->coef[p]);
    }

  if (d->options.start == Start::kWarm && !d->static_infeasible && d->n > 0) {
    Highs h;
    configure(h, d->options);
    if (h.passModel(lp) == HighsStatus::kOk && h.run() == HighsStatus::kOk &&
        h.getModelStatus() == HighsModelStatus::kOptimal && h.getBasis().valid) {
      d->root_basis = h.getBasis();
      d->has_root_basis = true;
    }
  }
  return d;
}

// One line describing the presolved LP (LP_RELAX_VERBOSE).
inline std::string describe(const Data& d) {
  int linked = 0;
  for (int l : d.col_link) linked += l >= 0;
  char buf[512];
  std::snprintf(buf, sizeof buf,
                "lp_relax: columns=%d (internal=%d linked=%d) rows=%d nonzeros=%zu "
                "objective_substituted=%s substitutions=%d unbounded_columns=%d fbbt_bounds=%d "
                "links=%zu links_without_column=%zu static_infeasible=%s input_columns=%d input_rows=%d",
                d.n, d.n - linked, linked, d.m, d.coef.size(), d.substitutions > 0 ? "yes" : "no",
                d.substitutions, d.unbounded_columns, d.fbbt_bounds, d.links(),
                static_cast<std::size_t>(std::count(d.link_col.begin(), d.link_col.end(), -1)),
                d.static_infeasible ? "yes" : "no", d.input_columns, d.input_rows);
  return buf;
}

// --------------------------------------------------------------------------
// Statistics, per instance (that is, per search thread).

struct Stats {
  long long calls = 0;
  long long lp_solves = 0;
  long long iterations = 0;
  long long failures = 0;  // calls that failed the node
  long long farkas_failures = 0;
  long long bound_tightened = 0;  // calls that moved the z bound
  long long fixings = 0;  // individual linked bound changes
  long long unsafe_skips = 0;  // calls returned unchanged (overflow, no finite dual bound, ...)
  long long repairs = 0;  // bounds or certificates found by the rational retry (not reported)
  // Skips by reason (not reported): an infeasible LP without a checked
  // certificate; a dual bound that needs an infinite side; anything else
  // (unbounded LP, no duals, overflow).
  long long skips_farkas = 0, skips_infinite = 0, skips_other = 0;
  long long adapt_skips = 0;  // calls the adaptive back-off returned unchanged
  double lp_seconds = 0;
  double call_seconds = 0;
};

// --------------------------------------------------------------------------
// Dual bounds and Farkas certificates, evaluated exactly.

// The sign a row's multiplier may take, as lp_bb clamps it.
inline i128 clamp_dual(char sense, i128 q) {
#ifdef LPRELAX_MUTANT_FLIP_SIGN  // mutation test: the wrong sign convention, unclamped
  (void)sense;
  return -q;
#else
  if (sense == 'L') q = std::max<i128>(q, 0);
  if (sense == 'G') q = std::min<i128>(q, 0);
  return q;
#endif
}

inline i128 clamp_ray(char sense, i128 q) {
  if (sense == 'L') q = std::max<i128>(q, 0);
  if (sense == 'G') q = std::min<i128>(q, 0);
  return q;
}

// Best rational approximation p/q of v with q <= max_den (continued
// fractions), accepted within a relative tolerance.
inline bool rationalise_one(double v, i64 max_den, i64& p, i64& q) {
  if (!std::isfinite(v)) return false;
  if (std::fabs(v) < 1e-12) { p = 0; q = 1; return true; }
  if (std::fabs(v) > 1e12) return false;
  const double tol = 1e-9 * std::max(1.0, std::fabs(v));
  i64 p0 = 0, q0 = 1, p1 = 1, q1 = 0;
  double x = v;
  for (int it = 0; it < 64; ++it) {
    const double a = std::floor(x);
    if (std::fabs(a) > 1e12) return false;
    const i64 ai = static_cast<i64>(a);
    const i64 p2 = ai * p1 + p0, q2 = ai * q1 + q0;
    if (q2 > max_den) return false;
    p0 = p1; q0 = q1; p1 = p2; q1 = q2;
    if (std::fabs(v - static_cast<double>(p1) / static_cast<double>(q1)) <= tol) {
      p = p1; q = q1;
      return true;
    }
    const double frac = x - a;
    if (frac < 1e-15) return false;
    x = 1.0 / frac;
  }
  return false;
}

// v_i ~ P_i / Q with a common denominator Q, or false.
inline bool rationalise(const std::vector<double>& v, std::vector<i128>& P, i128& Q) {
  constexpr i64 kMaxDen = 10000;
  constexpr i128 kMaxQ = i128{1} << 40;
  std::vector<i64> p(v.size()), q(v.size());
  Q = 1;
  for (std::size_t i = 0; i < v.size(); ++i) {
    if (!rationalise_one(v[i], kMaxDen, p[i], q[i])) return false;
    i128 a = Q, b = q[i];
    while (b != 0) { i128 t = a % b; a = b; b = t; }
    Q = Q / a * q[i];
    if (Q > kMaxQ) return false;
  }
  P.assign(v.size(), 0);
  for (std::size_t i = 0; i < v.size(); ++i) P[i] = i128{p[i]} * (Q / q[i]);
  return true;
}

enum class Eval { kOk, kOverflow, kInfiniteSide };

struct DualBound {
  bool ok = false;
  bool repaired = false;
  bool infinite_side = false;  // failed because a reduced cost selects an infinite side
  i128 scale = 0;  // S
  i128 bound = 0;  // B, scaled by S
  std::vector<i128> d;  // D_j, scaled by S
};

// D_j = S c_j - sum_i a_ij Y_i and B = sum_i Y_i b_i + sum_j max(D_j lb_j, D_j ub_j).
inline Eval evaluate_exact(const Data& data, const std::vector<i128>& Y, i128 S, const std::vector<i64>& lb,
                           const std::vector<i64>& ub, DualBound& r) {
  const int n = data.n, m = data.m;
  r.d.assign(n, 0);
  for (int j = 0; j < n; ++j)
    if (!mul(S, data.c[j], r.d[j])) return Eval::kOverflow;
  i128 B = 0;
  for (int i = 0; i < m; ++i) {
    if (Y[i] == 0) continue;
    i128 t;
    if (!mul(Y[i], data.rhs[i], t) || !add(B, t, B)) return Eval::kOverflow;
    for (int p = data.row_start[i]; p < data.row_start[i + 1]; ++p) {
      int j = data.col_index[p];
      if (!mul(Y[i], data.coef[p], t) || !add(r.d[j], -t, r.d[j])) return Eval::kOverflow;
    }
  }
  bool infinite = false;
  for (int j = 0; j < n; ++j) {
    if (r.d[j] == 0) continue;
    const i64 side = r.d[j] > 0 ? ub[j] : lb[j];
    if (!finite(side)) { infinite = true; continue; }
    i128 t;
    if (!mul(r.d[j], side, t) || !add(B, t, B)) return Eval::kOverflow;
  }
  if (infinite) return Eval::kInfiniteSide;
  r.scale = S;
  r.bound = B;
  r.ok = true;
  return Eval::kOk;
}

// Rounds y to Y = round(y 2^k) with the allowed signs and evaluates; when a
// reduced cost selects an infinite side, retries with y reconstructed as
// rationals over a common denominator Q (scale S = Q). Any Y with the
// allowed signs and any S > 0 give a valid bound, so the retry is as safe
// as the first attempt.
inline DualBound evaluate_dual(const Data& data, const std::vector<double>& y, const std::vector<i64>& lb,
                               const std::vector<i64>& ub) {
  DualBound r;
  const int m = data.m;
  const double scale = std::ldexp(1.0, data.options.scale_bits);
  std::vector<i128> Y(m);
  for (int i = 0; i < m; ++i) {
    double v = y[i] * scale;
    if (!std::isfinite(v) || std::fabs(v) > 9.0e15) return r;
    Y[i] = clamp_dual(data.row_sense[i], static_cast<i64>(std::llround(v)));
  }
  Eval e = evaluate_exact(data, Y, i128{1} << data.options.scale_bits, lb, ub, r);
  if (e != Eval::kInfiniteSide) return r;
  r = DualBound();
  r.infinite_side = true;
  std::vector<i128> P;
  i128 Q;
  if (!rationalise(y, P, Q)) return r;
  for (int i = 0; i < m; ++i) P[i] = clamp_dual(data.row_sense[i], P[i]);
  if (evaluate_exact(data, P, Q, lb, ub, r) == Eval::kOk) {
    r.repaired = true;
    r.infinite_side = false;
  }
  return r;
}

// Y with the allowed signs proves the box infeasible when the minimum of
// (Y A) x over the box exceeds Y b. The minimum needs the finite side of
// every column with g_j != 0.
inline Eval check_farkas(const Data& data, const std::vector<i128>& Y, const std::vector<i64>& lb,
                         const std::vector<i64>& ub, bool& proof) {
  const int n = data.n, m = data.m;
  proof = false;
  std::vector<i128> g(n, 0);
  i128 yb = 0;
  for (int i = 0; i < m; ++i) {
    if (Y[i] == 0) continue;
    i128 t;
    if (!mul(Y[i], data.rhs[i], t) || !add(yb, t, yb)) return Eval::kOverflow;
    for (int p = data.row_start[i]; p < data.row_start[i + 1]; ++p) {
      int j = data.col_index[p];
      if (!mul(Y[i], data.coef[p], t) || !add(g[j], t, g[j])) return Eval::kOverflow;
    }
  }
  i128 lo = 0;
  for (int j = 0; j < n; ++j) {
    if (g[j] == 0) continue;
    const i64 side = g[j] > 0 ? lb[j] : ub[j];
    if (!finite(side)) return Eval::kInfiniteSide;
    i128 t;
    if (!mul(g[j], side, t) || !add(lo, t, lo)) return Eval::kOverflow;
  }
  proof = lo > yb;
  return Eval::kOk;
}

// Tries the ray and its negation rounded at 2^k relative to its largest
// entry, as lp_bb does. When an attempt needs an infinite side, it also
// tries the ray reconstructed as rationals. Returns 0 (no proof), 1 (proof)
// or 2 (proof by the rational retry).
inline int certify_infeasible(const Data& data, const std::vector<double>& ray, const std::vector<i64>& lb,
                              const std::vector<i64>& ub) {
  const int m = data.m;
  double maxabs = 0;
  for (double v : ray) maxabs = std::max(maxabs, std::fabs(v));
  if (!(maxabs > 0) || !std::isfinite(maxabs)) return 0;
  bool infinite = false, proof = false;
  for (int sign : {1, -1}) {
    // Normalise so the largest entry is 2^k (lp_bb's arithmetic, exactly).
    const double scale = std::ldexp(1.0, data.options.scale_bits) / maxabs;
    std::vector<i128> Y(m);
    for (int i = 0; i < m; ++i)
      Y[i] = clamp_ray(data.row_sense[i], static_cast<i64>(std::llround(sign * ray[i] * scale)));
    const Eval e = check_farkas(data, Y, lb, ub, proof);
    if (proof) return 1;
    infinite |= e == Eval::kInfiniteSide;
  }
  if (!infinite) return 0;
  std::vector<double> norm(m);
  for (int i = 0; i < m; ++i) norm[i] = ray[i] / maxabs;
  std::vector<i128> P;
  i128 Q = 0;
  if (!rationalise(norm, P, Q)) return 0;
  for (int sign : {1, -1}) {
    std::vector<i128> Y(m);
    for (int i = 0; i < m; ++i) Y[i] = clamp_ray(data.row_sense[i], sign * P[i]);
    check_farkas(data, Y, lb, ub, proof);
    if (proof) return 2;
  }
  return 0;
}

// --------------------------------------------------------------------------
// The propagator

struct Solver {
  std::shared_ptr<const Data> data;
  std::unique_ptr<Highs> highs;  // only with options.reuse
  Stats stats;
  long long backoff = 0;  // the current back-off interval (options.adapt_cap)
  long long skip = 0;  // calls left to skip
  explicit Solver(std::shared_ptr<const Data> d) : data(std::move(d)) {}
};

// in and out hold the Data::variables() variables [z, v_1, ..., v_L].
// Returns false when the call left the bounds unchanged for a reason other
// than "nothing to prune" (a skip).
inline bool propagate_once(Solver& s, const blackbox::Input& in, const blackbox::Output& out) {
  using clock = std::chrono::steady_clock;
  const auto t0 = clock::now();
  const Data& d = *s.data;
  const int n = d.n;
  ++s.stats.calls;
  out.copy_from(in);
  auto done = [&](bool r) {
    s.stats.call_seconds += std::chrono::duration<double>(clock::now() - t0).count();
    return r;
  };
  for (std::size_t x = 0; x < d.variables(); ++x)
    if (in[x].lb() > in[x].ub()) return done(true);  // already failed; nothing to add
  // Internal maximisation: zlo is the incumbent bound, zhi the cap.
  const blackbox::Bounds z = in[0];
  const i128 zlo = d.maximise ? i128{z.lb()} : -i128{z.ub()};
  const i128 zhi = d.maximise ? i128{z.ub()} : -i128{z.lb()};
  blackbox::MutableBounds z_out = out[0];
  // Fails by emptying z, as lp_bb does (ub = lb - 1 when maximising, lb =
  // ub + 1 when minimising), without overflowing at the int64 extremes.
  auto fail = [&]() {
    ++s.stats.failures;
    const i64 l = z_out.lb(), u = z_out.ub();
    if (d.maximise && l > kNegInf) z_out.set_ub(l - 1);
    else if (!d.maximise && u < kPosInf) z_out.set_lb(u + 1);
    else if (l > kNegInf) z_out.set_ub(l - 1);
    else if (u < kPosInf) z_out.set_lb(u + 1);
    else { z_out.set_lb(1); z_out.set_ub(0); }
  };
  if (d.static_infeasible) { fail(); return done(true); }

  // The box: static bounds, intersected with the CP bounds of linked
  // columns. A CP bound beyond 2^53 is ignored (a relaxation). An empty
  // intersection fails: every point meets the static bounds.
  std::vector<i64> lb(d.lo), ub(d.hi);

  // Applies an exactly evaluated dual bound over the box: fail, cap z and,
  // with rcf, tighten the linked columns.
  auto apply_bound = [&](const DualBound& db) {
    const i128 S = db.scale;
    // c.x + offset <= B / S + offset; z is integer, so the cap rounds down.
    const i128 cap = floor_div(db.bound, S) + d.offset;
    if (cap < zlo) { fail(); return; }
    if (cap < zhi) {
      ++s.stats.bound_tightened;
      if (d.maximise) z_out.set_ub(static_cast<i64>(cap));
      else z_out.set_lb(-static_cast<i64>(cap));
    }
    if (!d.options.rcf) return;
    // An improving point has S (c.x + offset) >= S zlo, so moving a linked
    // column t away from its best bound needs |D_j| t <= B - S (zlo - offset).
    i128 zS, slack;
    if (!mul(zlo - d.offset, S, zS) || !add(db.bound, -zS, slack) || slack < 0) return;
    for (int j = 0; j < n; ++j) {
      const int l = d.col_link[j];
      const i128 dj = db.d[j];
      if (l < 0 || dj == 0 || lb[j] == ub[j]) continue;
#ifndef LPRELAX_MUTANT_OFF_BY_ONE  // mutation test: one step too far must be caught
      const i128 range = slack / (dj > 0 ? dj : -dj);  // floor, both >= 0
#else
      const i128 range = (slack - 1) / (dj > 0 ? dj : -dj);
#endif
      blackbox::MutableBounds v = out[d.link_var(l)];
      if (dj > 0) {  // best bound ub[j], finite since B is
        const i128 nb = i128{ub[j]} - range;
        if (nb > v.lb()) { v.set_lb(static_cast<i64>(nb)); ++s.stats.fixings; }
      } else {
        const i128 nb = i128{lb[j]} + range;
        if (nb < v.ub()) { v.set_ub(static_cast<i64>(nb)); ++s.stats.fixings; }
      }
    }
  };

  for (int j = 0; j < n; ++j) {
    const int l = d.col_link[j];
    if (l < 0) continue;
    const blackbox::Bounds v = in[d.link_var(l)];
    if (v.lb() >= -kLimit && v.lb() <= kLimit && (!finite(lb[j]) || v.lb() > lb[j])) lb[j] = v.lb();
    if (v.ub() >= -kLimit && v.ub() <= kLimit && (!finite(ub[j]) || v.ub() < ub[j])) ub[j] = v.ub();
    if (finite(lb[j]) && finite(ub[j]) && lb[j] > ub[j]) { fail(); return done(true); }
  }
  if (n == 0) {
    // Every column substituted away: the rows are constants and the
    // objective is the offset, so the dual bound is B = 0 with S = 1.
    for (int i = 0; i < d.m; ++i) {
      const i64 b = d.rhs[i];
      const bool holds = d.row_sense[i] == 'L' ? 0 <= b : d.row_sense[i] == 'G' ? 0 >= b : b == 0;
      if (!holds) { fail(); return done(true); }
    }
    if (d.sense != Sense::kSat) {
      DualBound zero;
      zero.ok = true;
      zero.scale = 1;
      apply_bound(zero);
    }
    return done(true);
  }

  // Solve the LP over the box.
  std::unique_ptr<Highs> local;
  Highs* h;
  if (d.options.reuse) {
    if (!s.highs) {
      s.highs = std::make_unique<Highs>();
      configure(*s.highs, d.options);
      s.highs->passModel(d.lp);
    }
    h = s.highs.get();
    h->clearSolver();
  } else {
    local = std::make_unique<Highs>();
    h = local.get();
    configure(*h, d.options);
  }
  std::vector<double> cl(n), cu(n);
  for (int j = 0; j < n; ++j) {
    cl[j] = finite(lb[j]) ? static_cast<double>(lb[j]) : -kHighsInf;
    cu[j] = finite(ub[j]) ? static_cast<double>(ub[j]) : kHighsInf;
  }
  if (d.options.reuse) {
    h->changeColsBounds(0, n - 1, cl.data(), cu.data());
  } else {
    HighsLp lp = d.lp;
    lp.col_lower_ = cl;
    lp.col_upper_ = cu;
    h->passModel(std::move(lp));
  }
  if (d.options.start == Start::kWarm && d.has_root_basis) h->setBasis(d.root_basis);
  const auto t1 = clock::now();
  HighsStatus run_status = h->run();
  s.stats.lp_seconds += std::chrono::duration<double>(clock::now() - t1).count();
  ++s.stats.lp_solves;
  s.stats.iterations += h->getInfo().simplex_iteration_count;
  const HighsModelStatus status = h->getModelStatus();

  if (run_status != HighsStatus::kError && status == HighsModelStatus::kInfeasible) {
    bool has_ray = false;
    std::vector<double> ray(d.m, 0.0);
    int proof = 0;
    if (d.m > 0 && h->getDualRay(has_ray, ray.data()) == HighsStatus::kOk && has_ray)
      proof = certify_infeasible(d, ray, lb, ub);
    if (proof == 0) { ++s.stats.unsafe_skips; ++s.stats.skips_farkas; return done(false); }
    if (proof == 2) ++s.stats.repairs;
    ++s.stats.farkas_failures;
    fail();
    return done(true);
  }
  if (d.sense == Sense::kSat) {
    // No objective: only infeasibility prunes.
    if (run_status == HighsStatus::kError || status != HighsModelStatus::kOptimal) {
      ++s.stats.unsafe_skips;
      ++s.stats.skips_other;
      return done(false);
    }
    return done(true);
  }
  if (run_status == HighsStatus::kError || !h->getSolution().dual_valid) {
    ++s.stats.unsafe_skips;
    ++s.stats.skips_other;
    return done(false);
  }
  // HiGHS reports row duals for a maximisation with the sign that makes
  // c - A^T y the column duals; on a <= row at its upper bound y >= 0.
  const DualBound db = evaluate_dual(d, h->getSolution().row_dual, lb, ub);
  if (!db.ok) {
    ++s.stats.unsafe_skips;
    ++(db.infinite_side ? s.stats.skips_infinite : s.stats.skips_other);
    return done(false);
  }
  if (db.repaired) ++s.stats.repairs;
  apply_bound(db);
  return done(true);
}

// propagate_once, behind the adaptive back-off (Options::adapt_cap). A
// skipped call returns its input unchanged, which is always sound: the LP
// only ever prunes, and the CP model alone decides every solution.
inline bool propagate(Solver& s, const blackbox::Input& in, const blackbox::Output& out) {
  const long long cap = s.data->options.adapt_cap;
  if (cap > 0 && s.skip > 0) {
    ++s.stats.calls;
    ++s.stats.adapt_skips;
    --s.skip;
    out.copy_from(in);
    return true;
  }
  const long long changes = s.stats.failures + s.stats.bound_tightened + s.stats.fixings;
  const long long solves = s.stats.lp_solves;
  const bool r = propagate_once(s, in, out);
  if (cap > 0 && s.stats.lp_solves > solves) {
    if (s.stats.failures + s.stats.bound_tightened + s.stats.fixings > changes) {
      s.backoff = 0;
    } else {
      s.backoff = std::min(cap, std::max<long long>(1, 2 * s.backoff));
      s.skip = s.backoff;
    }
  }
  return r;
}

}  // namespace lprelax
