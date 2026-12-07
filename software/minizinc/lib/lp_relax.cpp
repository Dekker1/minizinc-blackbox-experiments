/* -*- mode: C++; c-basic-offset: 2; indent-tabs-mode: nil -*- */

/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

// Automatic LP relaxation (local research extension). See lp_relax.hh for the design.

#include <minizinc/MIPdomains.hh>
#include <minizinc/astiterator.hh>
#include <minizinc/builtins.hh>
#include <minizinc/eval_par.hh>
#include <minizinc/file_utils.hh>
#include <minizinc/flat_exp.hh>
#include <minizinc/flatten_internal.hh>
#include <minizinc/lp_relax.hh>
#include <minizinc/optimize.hh>
#include <minizinc/parser.hh>
#include <minizinc/passes/compile_pass.hh>
#include <minizinc/typecheck.hh>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <fstream>
#include <mutex>
#include <functional>
#include <sstream>
#include <thread>
#include <unordered_map>
#include <unordered_set>

namespace MiniZinc {

PathStore::Path get_recorded_path(EnvI& env, const Expression* e);

namespace {

using i128 = __int128;

/// Largest magnitude of a matrix entry, right-hand side or bound that the LP keeps exactly:
/// HiGHS works in doubles, and the propagator's exact arithmetic expects 53-bit data.
const i128 kMaxExact = static_cast<i128>(1) << 53;
/// Largest power of two by which a float row may be scaled to make it integral
const int kMaxScale = 40;

/// Mode an expression's own annotations ask for: 1 lp_include, 0 lp_exclude, -1 neither
int own_mode(EnvI& env, Expression* e) {
  const Annotation& ann = Expression::ann(e);
  if (ann.isEmpty()) {
    return -1;
  }
  int mode = -1;
  for (auto* a : ann) {
    if (auto* id = Expression::dynamicCast<Id>(a)) {
      if (id->v() == env.constants.ann.lp_include) {
        return 1;  // lp_include wins over lp_exclude on the same expression
      }
      if (id->v() == env.constants.ann.lp_exclude) {
        mode = 0;
      }
    }
  }
  return mode;
}

/// Whether some strict subexpression of \a e is annotated lp_include
bool has_include_below(EnvI& env, Expression* e) {
  class Finder : public EVisitor {
  public:
    EnvI& env;
    Expression* root;
    bool found = false;
    Finder(EnvI& env0, Expression* root0) : env(env0), root(root0) {}
    bool enter(Expression* e) {
      if (found) {
        return false;
      }
      if (e != root && own_mode(env, e) == 1) {
        found = true;
        return false;
      }
      return true;
    }
  } finder(env, e);
  top_down(finder, e);
  return finder.found;
}

bool is_library_file(const std::vector<std::string>& libraryDirs, const ASTString& file) {
  std::string_view f(file.c_str(), file.size());
  if (f.empty()) {
    return true;
  }
  for (const auto& d : libraryDirs) {
    if (!d.empty() && f.size() >= d.size() && f.substr(0, d.size()) == d) {
      return true;
    }
  }
  return false;
}

std::string str128(i128 v) {
  if (v == 0) {
    return "0";
  }
  bool neg = v < 0;
  unsigned __int128 u = neg ? static_cast<unsigned __int128>(-(v + 1)) + 1
                            : static_cast<unsigned __int128>(v);
  std::string s;
  while (u > 0) {
    s.push_back(static_cast<char>('0' + static_cast<int>(u % 10)));
    u /= 10;
  }
  if (neg) {
    s.push_back('-');
  }
  return {s.rbegin(), s.rend()};
}

std::string json_escape(const std::string& s) {
  std::string out;
  for (char c : s) {
    switch (c) {
      case '"':
        out += "\\\"";
        break;
      case '\\':
        out += "\\\\";
        break;
      case '\n':
        out += "\\n";
        break;
      default:
        if (static_cast<unsigned char>(c) < 0x20) {
          char buf[8];
          snprintf(buf, sizeof(buf), "\\u%04x", c);
          out += buf;
        } else {
          out += c;
        }
    }
  }
  return out;
}

/// Smallest s in [0, kMaxScale] such that v * 2^s is an integer for every v, or -1
int dyadic_scale(const std::vector<double>& vs) {
  for (double v : vs) {
    if (!std::isfinite(v)) {
      return -1;
    }
  }
  for (int s = 0; s <= kMaxScale; ++s) {
    bool ok = true;
    for (double v : vs) {
      double x = std::ldexp(v, s);
      if (x != std::floor(x)) {
        ok = false;
        break;
      }
    }
    if (ok) {
      return s;
    }
  }
  return -1;
}

/// A term of a flat linear constraint: a variable or a constant
struct Term {
  VarDecl* vd = nullptr;
  bool isFloat = false;
  long long iv = 0;
  double fv = 0;
};

/// Classify the flat expression \a e (an Id or a literal) as a variable or a constant. Returns
/// false if it is neither (or an integer constant does not fit).
bool classify(EnvI& env, Expression* e, Term& t) {
  Expression* d = follow_id_to_decl(e);
  if (auto* vd = Expression::dynamicCast<VarDecl>(d)) {
    if (vd->e() == nullptr || !Expression::type(vd->e()).isPar()) {
      if (vd->type().dim() != 0 || vd->type().isOpt() || vd->type().st() != Type::ST_PLAIN) {
        return false;
      }
      t.vd = vd;
      return true;
    }
    d = vd->e();
  }
  Type ty = Expression::type(d);
  if (!ty.isPar() || ty.dim() != 0) {
    return false;
  }
  switch (ty.bt()) {
    case Type::BT_INT: {
      IntVal v = eval_int(env, d);
      if (!v.isFinite()) {
        return false;
      }
      t.iv = v.toInt();
      return true;
    }
    case Type::BT_BOOL:
      t.iv = eval_bool(env, d) ? 1 : 0;
      return true;
    case Type::BT_FLOAT:
      t.isFloat = true;
      t.fv = eval_float(env, d).toDouble();
      return std::isfinite(t.fv);
    default:
      return false;
  }
}

/// Collects the LP from a linear FlatZinc model
class Extractor {
public:
  EnvI& env;
  LPRelaxation& lp;
  std::unordered_map<VarDecl*, int> column;
  /// The flat constraint being extracted, for its path (attribute)
  Call* current = nullptr;

  /// The recorded path of \a e as text, or "" (attribute only)
  std::string pathOf(const Expression* e) {
    if (!lp.settings.wantPaths() || e == nullptr) {
      return "";
    }
    PathStore::Path p = get_recorded_path(env, e);
    return p == nullptr ? "" : PathStore::toString(p);
  }

  Extractor(EnvI& env0, LPRelaxation& lp0) : env(env0), lp(lp0) {}

  /// Column of \a vd, created with the bounds of its domain
  int col(VarDecl* vd) {
    auto it = column.find(vd);
    if (it != column.end()) {
      return it->second;
    }
    LPRelaxation::Column c;
    c.name = std::string(vd->id()->str().c_str());
    c.path = pathOf(vd);
    Expression* dom = vd->ti()->domain();
    switch (vd->type().bt()) {
      case Type::BT_BOOL:
        c.lb = 0;
        c.ub = 1;
        c.lbInf = c.ubInf = false;
        break;
      case Type::BT_INT:
        if (dom != nullptr) {
          Ref<IntSetVal> isv = eval_intset(env, dom);
          if (isv->empty()) {
            c.lb = 1;
            c.ub = 0;
            c.lbInf = c.ubInf = false;
          } else {
            IntVal lo = isv->min();
            IntVal hi = isv->max();
            if (lo.isFinite() && i128(lo.toInt()) >= -kMaxExact) {
              c.lb = lo.toInt();
              c.lbInf = false;
            }
            if (hi.isFinite() && i128(hi.toInt()) <= kMaxExact) {
              c.ub = hi.toInt();
              c.ubInf = false;
            }
          }
        }
        break;
      case Type::BT_FLOAT:
        c.kind = 'C';
        if (dom != nullptr) {
          Ref<FloatSetVal> fsv = eval_floatset(env, dom);
          if (!fsv->empty()) {
            // Rounded outward: a weaker bound is still valid
            FloatVal lo = fsv->min();
            FloatVal hi = fsv->max();
            if (lo.isFinite() && std::floor(lo.toDouble()) >= -static_cast<double>(kMaxExact)) {
              c.lb = static_cast<long long>(std::floor(lo.toDouble()));
              c.lbInf = false;
            }
            if (hi.isFinite() && std::ceil(hi.toDouble()) <= static_cast<double>(kMaxExact)) {
              c.ub = static_cast<long long>(std::ceil(hi.toDouble()));
              c.ubInf = false;
            }
          }
        }
        break;
      default:
        break;
    }
    int j = static_cast<int>(lp.columns.size());
    lp.columns.push_back(c);
    column.emplace(vd, j);
    return j;
  }

  /// A row under construction: sum coef * var + constant  (sense)  rhs
  struct Row {
    bool exact = true;
    bool isFloat = false;
    // Integer rows
    std::vector<std::pair<VarDecl*, i128>> iterms;
    i128 iconst = 0;
    i128 irhs = 0;
    // Float rows (double coefficients, exact when dyadic)
    std::vector<std::pair<VarDecl*, double>> fterms;
    std::vector<std::pair<double, double>> fconst;  // (coefficient, value)
    double frhs = 0;
  };

  void addIntTerm(Row& row, long long a, Expression* x) {
    Term t;
    if (!classify(env, x, t)) {
      row.exact = false;
      return;
    }
    if (t.vd != nullptr) {
      row.iterms.emplace_back(t.vd, a);
    } else if (t.isFloat) {
      row.exact = false;
    } else {
      row.iconst += i128(a) * t.iv;
    }
  }

  void addFloatTerm(Row& row, double a, Expression* x) {
    Term t;
    if (!classify(env, x, t)) {
      row.exact = false;
      return;
    }
    if (t.vd != nullptr) {
      row.fterms.emplace_back(t.vd, a);
    } else {
      row.fconst.emplace_back(a, t.isFloat ? t.fv : static_cast<double>(t.iv));
    }
  }

  /// Turn \a row into an integer row of the LP. Returns false if it cannot be represented
  /// exactly.
  bool finish(Row& row, char sense, const std::string& origin) {
    if (!row.exact) {
      return false;
    }
    std::vector<std::pair<VarDecl*, i128>> terms;
    i128 rhs = 0;
    if (!row.isFloat) {
      terms = row.iterms;
      rhs = row.irhs - row.iconst;
    } else {
      std::vector<double> cs{1.0};
      std::vector<double> vs{row.frhs};
      for (auto& t : row.fterms) {
        cs.push_back(t.second);
      }
      for (auto& c : row.fconst) {
        cs.push_back(c.first);
        vs.push_back(c.second);
      }
      int sc = dyadic_scale(cs);
      int sv = dyadic_scale(vs);
      if (sc < 0 || sv < 0) {
        return false;
      }
      auto toInt = [](double v, int s, i128& out) {
        double x = std::ldexp(v, s);
        if (std::fabs(x) > static_cast<double>(kMaxExact)) {
          return false;
        }
        out = static_cast<i128>(x);
        return true;
      };
      for (auto& t : row.fterms) {
        i128 c;
        if (!toInt(t.second, sc, c)) {
          return false;
        }
        terms.emplace_back(t.first, c << sv);
      }
      i128 r;
      if (!toInt(row.frhs, sv, r)) {
        return false;
      }
      rhs = r << sc;
      for (auto& cv : row.fconst) {
        i128 c;
        i128 v;
        if (!toInt(cv.first, sc, c) || !toInt(cv.second, sv, v)) {
          return false;
        }
        rhs -= c * v;
      }
      if (sc + sv > 0) {
        lp.scaledRows++;
      }
    }
    // Merge duplicate columns, in order of first occurrence
    std::vector<std::pair<int, i128>> merged;
    std::unordered_map<int, size_t> pos;
    for (auto& t : terms) {
      int j = col(t.first);
      auto it = pos.find(j);
      if (it == pos.end()) {
        pos.emplace(j, merged.size());
        merged.emplace_back(j, t.second);
      } else {
        merged[it->second].second += t.second;
      }
    }
    std::vector<std::pair<int, i128>> nz;
    for (auto& m : merged) {
      if (m.second != 0) {
        if (m.second > kMaxExact || m.second < -kMaxExact) {
          return false;
        }
        nz.push_back(m);
      }
    }
    if (rhs > kMaxExact || rhs < -kMaxExact) {
      return false;
    }
    if (nz.empty()) {
      bool ok = sense == 'E' ? rhs == 0 : rhs >= 0;
      if (!ok) {
        infeasible = true;
      }
      return true;
    }
    lp.rowSense.push_back(sense);
    lp.rhs.push_back(static_cast<long long>(rhs));
    for (auto& m : nz) {
      lp.rowCol.push_back(m.first);
      lp.rowCoef.push_back(static_cast<long long>(m.second));
    }
    lp.rowStart.push_back(static_cast<int>(lp.rowCol.size()));
    lp.rowOrigin.push_back(origin);
    if (lp.settings.wantPaths()) {
      lp.rowPath.push_back(pathOf(current));
    }
    return true;
  }

  bool infeasible = false;

  void constraint(Call* c) {
    current = c;
    std::string name(c->id().c_str());
    Row row;
    char sense = 'L';
    auto linear = [&](bool isFloat) {
      Ref<ArrayLit> as = eval_array_lit(env, c->arg(0));
      Ref<ArrayLit> xs = eval_array_lit(env, c->arg(1));
      if (as->size() != xs->size()) {
        row.exact = false;
        return;
      }
      row.isFloat = isFloat;
      for (unsigned int i = 0; i < as->size(); ++i) {
        if (isFloat) {
          addFloatTerm(row, eval_float(env, (*as)[i]).toDouble(), (*xs)[i]);
        } else {
          IntVal a = eval_int(env, (*as)[i]);
          if (!a.isFinite()) {
            row.exact = false;
            return;
          }
          addIntTerm(row, a.toInt(), (*xs)[i]);
        }
      }
      if (isFloat) {
        row.frhs = eval_float(env, c->arg(2)).toDouble();
      } else {
        IntVal r = eval_int(env, c->arg(2));
        if (!r.isFinite()) {
          row.exact = false;
          return;
        }
        row.irhs = r.toInt();
      }
    };
    // a - b (sense) offset
    auto binary = [&](bool isFloat, long long offset) {
      row.isFloat = isFloat;
      if (isFloat) {
        addFloatTerm(row, 1.0, c->arg(0));
        addFloatTerm(row, -1.0, c->arg(1));
        row.frhs = static_cast<double>(offset);
      } else {
        addIntTerm(row, 1, c->arg(0));
        addIntTerm(row, -1, c->arg(1));
        row.irhs = offset;
      }
    };
    if (name == "int_lin_eq" || name == "int_lin_le") {
      sense = name == "int_lin_eq" ? 'E' : 'L';
      linear(false);
    } else if (name == "float_lin_eq" || name == "float_lin_le" || name == "float_lin_lt") {
      // float_lin_lt is relaxed to <=
      sense = name == "float_lin_eq" ? 'E' : 'L';
      linear(true);
    } else if (name == "int_eq" || name == "int_le" || name == "bool_eq") {
      sense = name == "int_le" ? 'L' : 'E';
      binary(false, 0);
    } else if (name == "int_lt") {
      binary(false, -1);
    } else if (name == "float_eq" || name == "float_le" || name == "float_lt" ||
               name == "int2float") {
      // float_lt is relaxed to <=; int2float(a, b) is a = b
      sense = (name == "float_eq" || name == "int2float") ? 'E' : 'L';
      binary(true, 0);
    } else {
      lp.droppedConstraints[name]++;
      return;
    }
    if (!finish(row, sense, name)) {
      lp.droppedRows++;
      lp.droppedConstraints[name]++;
    }
  }
};

}  // namespace

// ---------------------------------------------------------------------------------------------
// Options

bool lp_relax_requested(EnvI& env, Model* m, const LPRelaxOptions& opts, std::string& annOptions) {
  annOptions.clear();
  bool annotated = false;
  class SolveFinder : public ItemVisitor {
  public:
    std::vector<SolveI*> solves;
    void vSolveI(SolveI* si) { solves.push_back(si); }
  } finder;
  iter_items(finder, m);
  for (SolveI* si : finder.solves) {
    std::vector<Expression*> remove;
    for (auto* a : si->ann()) {
      if (auto* id = Expression::dynamicCast<Id>(a)) {
        if (id->v() == env.constants.ann.lp_relax) {
          annotated = true;
          remove.push_back(a);
        }
      } else if (auto* c = Expression::dynamicCast<Call>(a)) {
        if (c->id() == env.constants.ann.lp_relax) {
          auto* sl = c->argCount() == 1 ? Expression::dynamicCast<StringLit>(c->arg(0)) : nullptr;
          if (sl == nullptr) {
            throw TypeError(env, Expression::loc(c),
                            "lp_relax expects a string literal of options");
          }
          annotated = true;
          annOptions += (annOptions.empty() ? "" : ",") + std::string(sl->v().c_str());
          remove.push_back(a);
        }
      }
    }
    for (auto* a : remove) {
      si->ann().remove(a);
    }
  }
  switch (opts.force) {
    case LPRelaxOptions::Force::ON:
      return true;
    case LPRelaxOptions::Force::OFF:
      return false;
    default:
      return annotated;
  }
}

namespace {
/// The non-negative integer after the `=' of \a tok
long long parse_limit(const std::string& tok) {
  std::string v = tok.substr(tok.find('=') + 1);
  if (v.empty() || v.size() > 15 || v.find_first_not_of("0123456789") != std::string::npos) {
    throw Error("lp_relax: option `" + tok + "' needs a non-negative integer");
  }
  return std::stoll(v);
}
}  // namespace

LPRelaxSettings lp_relax_settings(const std::string& annOptions, const std::string& cmdline) {
  LPRelaxSettings s;
  std::vector<std::string> passthrough;
  for (const std::string* src : {&annOptions, &cmdline}) {
    std::string tok;
    std::istringstream in(*src);
    while (std::getline(in, tok, ',')) {
      // Trim
      size_t b = tok.find_first_not_of(" \t\n");
      size_t e = tok.find_last_not_of(" \t\n");
      if (b == std::string::npos) {
        continue;
      }
      tok = tok.substr(b, e - b + 1);
      if (tok == "default=include") {
        s.defaultInclude = true;
      } else if (tok == "default=exclude") {
        s.defaultInclude = false;
      } else if (tok == "link=all") {
        s.linkAnnotatedOnly = false;
      } else if (tok == "link=annotated") {
        s.linkAnnotatedOnly = true;
      } else if (tok == "link-unused") {
        s.linkUnused = true;
      } else if (tok == "rcf") {
        s.rcf = true;
      } else if (tok == "bound") {
        s.rcf = false;
      } else if (tok.rfind("max-columns=", 0) == 0) {
        s.maxColumns = parse_limit(tok);
      } else if (tok.rfind("max-nonzeros=", 0) == 0) {
        s.maxNonzeros = parse_limit(tok);
      } else if (tok.rfind("max-side-time=", 0) == 0) {
        s.maxSideSeconds = parse_limit(tok);
      } else if (tok.rfind("max-rcf-links=", 0) == 0) {
        s.maxRcfLinks = parse_limit(tok);
      } else if (tok == "attribute") {
        s.attribute = true;
      } else if (tok == "relax") {
        s.relaxLibrary = "lp_relax";
      } else if (tok.rfind("relax-library=", 0) == 0) {
        s.relaxLibrary = tok.substr(tok.find('=') + 1);
        if (s.relaxLibrary.empty()) {
          throw Error("lp_relax: option `" + tok + "' needs a directory");
        }
      } else if (tok.rfind("include-calls=", 0) == 0 || tok.rfind("exclude-calls=", 0) == 0) {
        auto& names = tok[0] == 'i' ? s.includeCalls : s.excludeCalls;
        std::string name;
        std::istringstream list(tok.substr(tok.find('=') + 1));
        while (std::getline(list, name, '+')) {
          if (name.empty() || name.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOP"
                                                     "QRSTUVWXYZ0123456789_") != std::string::npos) {
            throw Error("lp_relax: option `" + tok + "' needs names separated by +");
          }
          names.push_back(name);
        }
        if (names.empty()) {
          throw Error("lp_relax: option `" + tok + "' needs names separated by +");
        }
      } else if (tok.rfind("default=", 0) == 0 || tok.rfind("link=", 0) == 0) {
        throw Error("lp_relax: unknown option `" + tok + "'");
      } else {
        for (char c : tok) {
          if ((std::isalnum(static_cast<unsigned char>(c)) == 0) && c != '=' && c != '_' &&
              c != '.' && c != '-') {
            throw Error("lp_relax: malformed option `" + tok + "'");
          }
        }
        passthrough.push_back(tok);
      }
    }
  }
  s.propagatorOptions = passthrough;
  return s;
}

// ---------------------------------------------------------------------------------------------
// The LP side compilation

bool lp_relax_filter(EnvI& env, const Ctx& ctx, Expression* e, VarDecl* r, VarDecl* b, EE& ret,
                     int& saved) {
  saved = -1;
  LPRelaxPassState& st = *env.lpPass;
  Type ty = Expression::type(e);
  int own = own_mode(env, e);
  bool constraint = ty.isvar() && ty.bt() == Type::BT_BOOL && ty.dim() == 0 && !ty.isOpt();
  switch (Expression::eid(e)) {
    case Expression::E_ID:
    case Expression::E_VARDECL:
    case Expression::E_ANON:
    case Expression::E_ARRAYLIT:
      constraint = false;
      break;
    default:
      break;
  }
  if (!constraint) {
    return false;
  }
  bool include = own >= 0 ? own == 1 : st.include;
  if (!include && !has_include_below(env, e)) {
    st.excludedExpressions++;
    if (ctx.b == C_ROOT) {
      ret.r = bind(env, ctx, r, env.constants.literalTrue);
    } else {
      // Any value of a fresh Boolean is allowed: a relaxation in every context
      auto ti = make<TypeInst>(Location().introduce(), Type::varbool());
      Ref<VarDecl> vd = new_vardecl(env, Ctx(), ti, nullptr, nullptr, nullptr);
      ret.r = bind(env, ctx, r, vd->id());
    }
    ret.b = bind(env, Ctx(), b, env.constants.literalTrue);
    return true;
  }
  if (include != st.include) {
    saved = st.include ? 1 : 0;
    st.include = include;
  }
  return false;
}

void lp_relax_record_links(EnvI& env) {
  LPRelaxPassState& st = *env.lpPass;
  auto boolToInt = [&](Expression* x) -> Ref<Expression> {
    if (Expression::type(x).isPar()) {
      return IntLit::a(eval_bool(env, x) ? 1 : 0);
    }
    Ref<Call> c = Call::a(Location().introduce(), env.constants.ids.bool2int, {x});
    c->type(Type::varint());
    c->decl(env.model->matchFn(env, c, false));
    return flat_exp(env, Ctx(), c, nullptr, env.constants.varTrue).r;
  };
  for (Item* it : *env.model) {
    auto* vdi = it->dynamicCast<VarDeclI>();
    if (vdi == nullptr || vdi->removed()) {
      continue;
    }
    VarDecl* vd = vdi->e();
    Type ty = vd->type();
    if (!ty.isvar() || ty.isOpt() || ty.st() != Type::ST_PLAIN ||
        (ty.bt() != Type::BT_INT && ty.bt() != Type::BT_BOOL)) {
      continue;
    }
    if (vd->id()->idn() != -1 || vd->id()->v() == "_objective" ||
        is_library_file(st.libraryDirs, Expression::loc(vd).filename())) {
      continue;
    }
    if (st.settings.linkAnnotatedOnly) {
      bool linked = false;
      for (auto* a : Expression::ann(vd)) {
        if (auto* id = Expression::dynamicCast<Id>(a)) {
          linked = linked || id->v() == env.constants.ann.lp_link;
        }
      }
      if (!linked) {
        continue;
      }
    }
    std::string name(vd->id()->v().c_str());
    bool isBool = ty.bt() == Type::BT_BOOL;
    if (vd->flat() == nullptr) {
      st.unlinkedVariables++;
      continue;
    }
    if (ty.dim() == 0) {
      Ref<Expression> x = vd->flat()->id();
      if (isBool) {
        x = boolToInt(x);
      }
      st.recorded.push_back({name, -1, x, isBool});
    } else {
      auto* al = Expression::dynamicCast<ArrayLit>(follow_id(vd->flat()->id()));
      if (al == nullptr) {
        st.unlinkedVariables++;
        continue;
      }
      Ref<ArrayLit> keep = al;
      for (unsigned int i = 0; i < al->size(); ++i) {
        Ref<Expression> x = (*al)[i];
        if (isBool) {
          x = boolToInt(x);
        }
        st.recorded.push_back({name, static_cast<int>(i), x, isBool});
      }
    }
  }
}

namespace {

/// Prepare the copied model for the side compilation (before typechecking)
void prepare_side_model(EnvI& env, Model* m, LPRelaxPassState& st) {
  for (Item* it : *m) {
    if (auto* oi = it->dynamicCast<OutputI>()) {
      oi->remove();
    } else if (auto* si = it->dynamicCast<SolveI>()) {
      si->ann().clear();
    } else if (auto* vdi = it->dynamicCast<VarDeclI>()) {
      VarDecl* vd = vdi->e();
      if (own_mode(env, vd) != 0 || vd->e() == nullptr) {
        continue;
      }
      if (!vd->ti()->type().isvar()) {
        throw TypeError(env, Expression::loc(vd),
                        "lp_exclude on the parameter `" + std::string(vd->id()->str().c_str()) +
                            "': only variable definitions can be left out of the LP");
      }
      for (auto* r : vd->ti()->ranges()) {
        if (r->domain() == nullptr) {
          throw TypeError(env, Expression::loc(vd),
                          "lp_exclude on the array `" + std::string(vd->id()->str().c_str()) +
                              "' needs explicit index sets");
        }
      }
      vd->e(nullptr);
      st.excludedDefinitions++;
    }
  }
}

/// Count lp_include / lp_exclude annotations on expressions that are not constraints, such as
/// the `1` of `constraint x <= 1 :: lp_exclude` (after typechecking)
void find_misplaced(EnvI& env, Model* m, LPRelaxPassState& st) {
  class Finder : public EVisitor {
  public:
    EnvI& env;
    LPRelaxPassState& st;
    Finder(EnvI& env0, LPRelaxPassState& st0) : env(env0), st(st0) {}
    bool enter(Expression* e) {
      if (own_mode(env, e) < 0 || Expression::isa<VarDecl>(e)) {
        return true;
      }
      Type ty = Expression::type(e);
      bool constraint = ty.isvar() && ty.bt() == Type::BT_BOOL && ty.dim() == 0 &&
                        !ty.isOpt() && !Expression::isa<Id>(e) && !Expression::isa<ArrayLit>(e);
      if (!constraint && st.misplacedAnnotations++ == 0) {
        st.firstMisplaced = Expression::loc(e).toString();
      }
      return true;
    }
  } finder(env, st);
  for (Item* it : *m) {
    if (auto* ci = it->dynamicCast<ConstraintI>()) {
      top_down(finder, ci->e());
    } else if (auto* vdi = it->dynamicCast<VarDeclI>()) {
      if (vdi->e()->e() != nullptr && !is_library_file(st.libraryDirs, it->loc().filename())) {
        top_down(finder, vdi->e()->e());
      }
    }
  }
}

/// Renumber the columns of \a lp: the linked columns in the order of the model's top-level
/// declarations, then the auxiliary columns in order of first use, then the objective column.
/// The extractor creates columns in order of first use, which follows the order in which the
/// constraints happen to be flattened. The LP is the same either way, but the simplex method can
/// pick a different optimal basis when the optimum is degenerate, and with it different reduced
/// costs. Declaration order is the order a hand-written LP over an array of variables uses.
void renumber_columns(LPRelaxation& lp, int objCol) {
  const int n = static_cast<int>(lp.columns.size());
  std::vector<int> order;
  std::vector<bool> placed(n, false);
  order.reserve(n);
  for (const auto& link : lp.links) {
    order.push_back(link.column);
    placed[link.column] = true;
  }
  for (int j = 0; j < n; ++j) {
    if (!placed[j] && j != objCol) {
      order.push_back(j);
    }
  }
  if (objCol >= 0) {
    order.push_back(objCol);
  }
  std::vector<int> newIndex(n);
  std::vector<LPRelaxation::Column> columns;
  columns.reserve(n);
  for (int k = 0; k < n; ++k) {
    newIndex[order[k]] = k;
    columns.push_back(std::move(lp.columns[order[k]]));
  }
  lp.columns = std::move(columns);
  for (auto& link : lp.links) {
    link.column = newIndex[link.column];
  }
  for (auto& term : lp.objective) {
    term.first = newIndex[term.first];
  }
  // Each row's entries in increasing column order
  std::vector<std::pair<int, long long>> entries;
  for (size_t r = 0; r + 1 < lp.rowStart.size(); ++r) {
    entries.clear();
    for (int k = lp.rowStart[r]; k < lp.rowStart[r + 1]; ++k) {
      entries.emplace_back(newIndex[lp.rowCol[k]], lp.rowCoef[k]);
    }
    std::sort(entries.begin(), entries.end());
    for (size_t i = 0; i < entries.size(); ++i) {
      lp.rowCol[lp.rowStart[r] + i] = entries[i].first;
      lp.rowCoef[lp.rowStart[r] + i] = entries[i].second;
    }
  }
}

/// The part of a row, from the path text of its flat constraint (PathStore::toString, frames
/// `file|l1|c1|l2|c2|kind|name` separated by `;`): its construct, the innermost call in the
/// model's own files that only iterates or wraps (forall, sum, redundant_constraint, ...), or
/// "linear" where the model states the linear constraint itself; and its route, the first
/// predicate of the linear library on the way down. lp-auto/parts.py names parts the same way.
struct RowPart {
  std::string construct;
  std::string route;
};

RowPart row_part(const std::string& path, const std::vector<std::string>& libraryDirs,
                 const std::vector<std::string>& lpLibraries) {
  static const std::unordered_set<std::string> wrappers{
      "forall", "exists", "sum", "product", "lin_exp", "bool2int", "redundant_constraint",
      "mzn_redundant_constraint", "symmetry_breaking_constraint",
      "mzn_symmetry_breaking_constraint", "implied_constraint", "assert", "trace"};
  RowPart part;
  // A path that common subexpression elimination shared holds several, after `;;`: the first
  std::string first = path.substr(0, path.find(";;"));
  std::istringstream frames(first);
  std::string frame;
  while (std::getline(frames, frame, ';')) {
    std::vector<std::string> f;
    std::istringstream fields(frame);
    std::string field;
    while (std::getline(fields, field, '|')) {
      f.push_back(field);
    }
    if (f.size() < 7 || f[5] != "ca") {
      continue;
    }
    std::string name = f[6];
    size_t at = name.find('@');
    if (at != std::string::npos) {
      name = name.substr(at + 1);
    }
    ASTString file(f[0]);
    bool library = is_library_file(libraryDirs, file);
    if (!library) {
      if (wrappers.count(name) == 0) {
        part.construct = name;
      }
    } else if (part.route.empty()) {
      bool lpLibrary =
          f[0].size() >= 14 && f[0].compare(f[0].size() - 14, 14, "linear.lib.mzn") == 0;
      for (const auto& d : lpLibraries) {
        lpLibrary = lpLibrary || f[0].rfind(d, 0) == 0;
      }
      if (lpLibrary) {
        part.route = name;
      }
    }
  }
  auto builtin = [](const std::string& n) {
    for (const char* prefix : {"int_", "float_", "bool_"}) {
      if (n.rfind(prefix, 0) == 0) {
        std::string rest = n.substr(std::string(prefix).size());
        if (rest.rfind("lin_", 0) == 0) {
          rest = rest.substr(4);
        }
        for (const char* op : {"eq", "ne", "le", "lt", "ge", "gt", "clause", "and", "or", "xor",
                               "not"}) {
          if (rest.rfind(op, 0) == 0) {
            return true;
          }
        }
      }
    }
    return false;
  };
  if (part.construct.empty() || builtin(part.construct)) {
    part.construct = "linear";
  }
  return part;
}

/// Apply include-calls and exclude-calls to the rows of \a lp (by row_part), then drop the
/// columns that no row uses, renumbering \a column and \a objCol. The rows of the objective
/// always stay. Rows without a path come from the linear library's domain pass (MIPdomains),
/// which encodes a variable's domain with 0/1 indicators that have no path; which of them stay
/// is decided below from the rows kept.
void select_rows(LPRelaxation& lp, std::unordered_map<VarDecl*, int>& column, int& objCol,
                 const std::vector<std::string>& libraryDirs,
                 const std::vector<std::string>& lpLibraries) {
  const auto& inc = lp.settings.includeCalls;
  const auto& exc = lp.settings.excludeCalls;
  auto named = [](const std::vector<std::string>& names, const RowPart& p) {
    return std::find(names.begin(), names.end(), p.construct) != names.end() ||
           std::find(names.begin(), names.end(), p.route) != names.end();
  };
  const size_t m = lp.rowSense.size();
  std::vector<char> keep(m, 0);  // 1 keep, 0 drop, 2 undecided (no path)
  std::unordered_map<std::string, bool> decided;  // by path text
  for (size_t r = 0; r < m; ++r) {
    const std::string& path = lp.rowPath[r];
    bool objective = false;
    for (int k = lp.rowStart[r]; k < lp.rowStart[r + 1]; ++k) {
      objective = objective || lp.rowCol[k] == objCol;
    }
    if (objective) {
      keep[r] = 1;
    } else if (path.empty()) {
      keep[r] = 2;
    } else {
      auto it = decided.find(path);
      if (it == decided.end()) {
        RowPart p = row_part(path, libraryDirs, lpLibraries);
        it = decided.emplace(path, (inc.empty() || named(inc, p)) && !named(exc, p)).first;
      }
      keep[r] = static_cast<char>(it->second);
    }
  }
  std::vector<bool> anchor(lp.columns.size(), false);
  auto anchorKept = [&] {
    for (size_t r = 0; r < m; ++r) {
      if (keep[r] == 1) {
        for (int k = lp.rowStart[r]; k < lp.rowStart[r + 1]; ++k) {
          anchor[lp.rowCol[k]] = true;
        }
      }
    }
  };
  anchorKept();
  // Domain rows. A row of the domain pass connects indicators (columns without a path) with
  // variables (columns with one). First, a row stays only if each of its variables is in a kept
  // row.
  std::vector<size_t> domainRows;
  for (size_t r = 0; r < m; ++r) {
    if (keep[r] != 2) {
      continue;
    }
    domainRows.push_back(r);
    bool anchored = true;
    for (int k = lp.rowStart[r]; k < lp.rowStart[r + 1]; ++k) {
      int j = lp.rowCol[k];
      anchored = anchored && (lp.columns[j].path.empty() || anchor[j]);
    }
    keep[r] = static_cast<char>(anchored ? 3 : 0);  // 3: kept so far
  }
  // Then, by groups of rows that share indicators: a group whose kept rows mention only one
  // variable encodes that variable's domain and nothing else, which the LP relaxation implies by
  // the variable's bounds (x = sum v * b_v with sum b_v = 1 projects onto lb <= x <= ub), so the
  // group goes. A group that ties two variables (x <= t <-> b, say) stays.
  std::unordered_map<int, size_t> groupOf;  // indicator column -> first row index in domainRows
  std::vector<size_t> parent(domainRows.size());
  for (size_t i = 0; i < parent.size(); ++i) {
    parent[i] = i;
  }
  std::function<size_t(size_t)> find = [&](size_t i) {
    while (parent[i] != i) {
      parent[i] = parent[parent[i]];
      i = parent[i];
    }
    return i;
  };
  std::vector<bool> hasIndicator(domainRows.size(), false);
  for (size_t i = 0; i < domainRows.size(); ++i) {
    size_t r = domainRows[i];
    for (int k = lp.rowStart[r]; k < lp.rowStart[r + 1]; ++k) {
      int j = lp.rowCol[k];
      if (!lp.columns[j].path.empty() || j == objCol) {
        continue;
      }
      hasIndicator[i] = true;
      auto [it, fresh] = groupOf.emplace(j, i);
      if (!fresh) {
        parent[find(i)] = find(it->second);
      }
    }
  }
  std::unordered_map<size_t, std::unordered_set<int>> variables;  // group -> kept variables
  std::unordered_map<size_t, bool> indicators;                    // group -> has indicators
  for (size_t i = 0; i < domainRows.size(); ++i) {
    size_t g = find(i);
    indicators[g] = indicators[g] || hasIndicator[i];
    size_t r = domainRows[i];
    if (keep[r] == 3) {
      for (int k = lp.rowStart[r]; k < lp.rowStart[r + 1]; ++k) {
        if (!lp.columns[lp.rowCol[k]].path.empty()) {
          variables[g].insert(lp.rowCol[k]);
        }
      }
    }
  }
  for (size_t i = 0; i < domainRows.size(); ++i) {
    size_t g = find(i);
    size_t r = domainRows[i];
    bool tie = !indicators[g] || variables[g].size() >= 2;
    keep[r] = static_cast<char>(keep[r] == 3 && tie);
  }
  // Rebuild the rows
  LPRelaxation kept;
  for (size_t r = 0; r < m; ++r) {
    if (keep[r] != 1) {
      lp.excludedRows++;
      continue;
    }
    kept.rowSense.push_back(lp.rowSense[r]);
    kept.rhs.push_back(lp.rhs[r]);
    for (int k = lp.rowStart[r]; k < lp.rowStart[r + 1]; ++k) {
      kept.rowCol.push_back(lp.rowCol[k]);
      kept.rowCoef.push_back(lp.rowCoef[k]);
    }
    kept.rowStart.push_back(static_cast<int>(kept.rowCol.size()));
    kept.rowOrigin.push_back(lp.rowOrigin[r]);
    kept.rowPath.push_back(lp.rowPath[r]);
  }
  lp.rowSense = std::move(kept.rowSense);
  lp.rhs = std::move(kept.rhs);
  lp.rowStart = std::move(kept.rowStart);
  lp.rowCol = std::move(kept.rowCol);
  lp.rowCoef = std::move(kept.rowCoef);
  lp.rowOrigin = std::move(kept.rowOrigin);
  lp.rowPath = std::move(kept.rowPath);
  // Drop the columns that are left in no row
  std::vector<int> newIndex(lp.columns.size(), -1);
  std::vector<bool> used(lp.columns.size(), false);
  for (int j : lp.rowCol) {
    used[j] = true;
  }
  if (objCol >= 0) {
    used[objCol] = true;
  }
  std::vector<LPRelaxation::Column> columns;
  for (size_t j = 0; j < lp.columns.size(); ++j) {
    if (used[j]) {
      newIndex[j] = static_cast<int>(columns.size());
      columns.push_back(std::move(lp.columns[j]));
    }
  }
  lp.columns = std::move(columns);
  for (int& j : lp.rowCol) {
    j = newIndex[j];
  }
  for (auto& term : lp.objective) {
    term.first = newIndex[term.first];
  }
  if (objCol >= 0) {
    objCol = newIndex[objCol];
  }
  for (auto it = column.begin(); it != column.end();) {
    if (newIndex[it->second] < 0) {
      it = column.erase(it);
    } else {
      it->second = newIndex[it->second];
      ++it;
    }
  }
}

/// Extract the LP from the flat linear model of \a env
void extract(EnvI& env, LPRelaxPassState& st, LPRelaxation& lp, bool& infeasible) {
  Extractor ex(env, lp);
  Model* flat = env.flat();
  for (Item* it : *flat) {
    if (it->removed()) {
      continue;
    }
    if (auto* ci = it->dynamicCast<ConstraintI>()) {
      if (auto* c = Expression::dynamicCast<Call>(ci->e())) {
        ex.constraint(c);
      } else if (!Expression::equal(ci->e(), env.constants.literalTrue)) {
        lp.droppedConstraints["<non-call>"]++;
      }
    }
  }
  // Objective
  SolveI* si = flat->solveItem();
  int objCol = -1;
  if (si != nullptr && si->st() != SolveI::ST_SAT) {
    Term t;
    if (classify(env, si->e(), t) && t.vd != nullptr) {
      if (t.vd->type().bt() == Type::BT_FLOAT) {
        env.addWarning("lp_relax: float objective; the LP relaxation only checks feasibility");
      } else {
        objCol = ex.col(t.vd);
        // The objective variable's declared domain is not a row of the LP: the propagator reads
        // its current bounds at every call, and as a static row it would only change which
        // optimal dual solution the simplex method returns
        lp.columns[objCol].lbInf = true;
        lp.columns[objCol].ubInf = true;
        lp.sense = si->st() == SolveI::ST_MIN ? "min" : "max";
        lp.objective.emplace_back(objCol, 1);
      }
    }
  }
  if (!lp.settings.includeCalls.empty() || !lp.settings.excludeCalls.empty()) {
    select_rows(lp, ex.column, objCol, st.libraryDirs, st.lpLibraries);
  }
  // Columns that rows or the objective use
  std::vector<bool> used(lp.columns.size(), false);
  for (int j : lp.rowCol) {
    used[j] = true;
  }
  if (objCol >= 0) {
    used[objCol] = true;
  }
  // Links
  std::vector<bool> linked(lp.columns.size(), false);
  for (auto& rec : st.recorded) {
    Term t;
    if (!classify(env, rec.e.get(), t) || t.vd == nullptr) {
      st.unlinkedVariables++;  // fixed, or not a variable of the linear model
      continue;
    }
    auto colIt = ex.column.find(t.vd);
    if (colIt != ex.column.end() && colIt->second == objCol) {
      continue;  // the objective column is the propagator's z
    }
    if (colIt == ex.column.end() || !used[colIt->second] || linked[colIt->second]) {
      st.unlinkedVariables++;  // in no row, or already linked to another element
      continue;
    }
    linked[colIt->second] = true;
    lp.links.push_back({rec.name, rec.index, colIt->second, rec.isBool});
  }
  renumber_columns(lp, objCol);
  infeasible = ex.infeasible;
}

/// Cancels an environment's flattening after a time budget, unless stopped first.
class SideWatchdog {
public:
  SideWatchdog(EnvI& env, long long seconds, std::atomic<bool>& fired) {
    if (seconds <= 0) {
      return;
    }
    _thread = std::thread([this, &env, seconds, &fired] {
      std::unique_lock<std::mutex> lock(_mutex);
      if (!_cv.wait_for(lock, std::chrono::seconds(seconds), [this] { return _done; })) {
        fired = true;
        env.cancel();
      }
    });
  }
  ~SideWatchdog() {
    {
      std::lock_guard<std::mutex> lock(_mutex);
      _done = true;
    }
    _cv.notify_all();
    if (_thread.joinable()) {
      _thread.join();
    }
  }
  SideWatchdog(const SideWatchdog&) = delete;
  SideWatchdog& operator=(const SideWatchdog&) = delete;

private:
  std::mutex _mutex;
  std::condition_variable _cv;
  bool _done = false;
  std::thread _thread;
};

}  // namespace

std::shared_ptr<LPRelaxation> lp_relax_build(Env& env, std::vector<std::string> includePaths,
                                             const std::vector<std::string>& libraryDirs,
                                             const std::string& linearLib,
                                             const CompilePassFlags& cflags0,
                                             const FlatteningOptions& fopts0,
                                             const LPRelaxSettings& settings,
                                             const LPRelaxOptions& opts, std::ostream& log) {
  auto start = std::chrono::steady_clock::now();
  CompilePassFlags cflags = cflags0;
  auto lp = std::make_shared<LPRelaxation>();
  lp->settings = settings;
  lp->library = opts.library;
  std::atomic<bool> outOfTime{false};
  // A finished LP has at most columns + nonzeros items (each row has a nonzero); the side's
  // flat model also holds items that later passes remove, hence the factor.
  const size_t itemLimit =
      settings.maxColumns > 0 && settings.maxNonzeros > 0
          ? 2 * static_cast<size_t>(settings.maxColumns + settings.maxNonzeros)
          : 0;
  // The libraries the side compilation searches before the model's include paths: the
  // relaxation library (if any) first, then the linear library. A missing relaxation library
  // is an error of the options, not a failure of the side compilation.
  std::vector<std::string> lpLibraries;
  if (!settings.relaxLibrary.empty()) {
    std::string dir = settings.relaxLibrary;
    if (dir == "lp_relax") {
      // The standard library's, next to the linear library
      std::string base = linearLib;
      while (!base.empty() && base.back() == '/') {
        base.pop_back();
      }
      dir = base.substr(0, base.find_last_of('/') + 1) + "lp_relax";
    }
    dir = FileUtils::file_path(dir);
    if (!FileUtils::directory_exists(dir)) {
      throw Error("lp_relax: no relaxation library at " + dir);
    }
    lpLibraries.push_back(dir + "/");
  }
  lpLibraries.push_back(linearLib);
  try {
    std::unique_ptr<Env> side(change_library(env, includePaths, lpLibraries, cflags, false));
    EnvI& senv = side->envi();
    senv.flatItemLimit = itemLimit;
    // Declared after `side`, so it stops before the side environment goes away.
    SideWatchdog watchdog(senv, settings.maxSideSeconds, outOfTime);
    senv.ignoreUnknownIds = true;
    senv.lpPass = std::make_unique<LPRelaxPassState>();
    LPRelaxPassState& st = *senv.lpPass;
    st.settings = settings;
    st.libraryDirs = libraryDirs;
    st.libraryDirs.insert(st.libraryDirs.end(), lpLibraries.begin(), lpLibraries.end());
    st.lpLibraries = lpLibraries;

    prepare_side_model(senv, side->model(), st);

    std::vector<TypeError> typeErrors;
    typecheck(*side, side->model(), typeErrors, false, cflags.allowMultiAssign);
    if (!typeErrors.empty()) {
      throw MultipleErrors<TypeError>(typeErrors);
    }
    register_builtins(*side);
    side->model()->checkFnValid(senv, typeErrors);
    if (!typeErrors.empty()) {
      throw MultipleErrors<TypeError>(typeErrors);
    }
    find_misplaced(senv, side->model(), st);

    FlatteningOptions fopts = fopts0;
    fopts.lpRelaxation = nullptr;
    fopts.collectMznPaths = settings.wantPaths();
    fopts.annotateMznPathsOnly = settings.wantPaths();
    fopts.detailedTiming = false;
    fopts.verbose = false;
    flatten(*side, fopts);
    if (senv.failed()) {
      lp->status = "unsat";
      lp->message = "the linear compilation of the model is unsatisfiable";
    }
    if (lp->status == "added" && !cflags.noMIPdomains) {
      mip_domains(*side, false);
    }
    if (lp->status == "added" && cflags.optimize) {
      optimize(*side, cflags.chainCompression);
    }
    if (opts.verbose && !side->warnings().empty()) {
      log << "% lp_relax: warnings of the LP side compilation:\n";
      side->dumpWarnings(log, false, false);
    }
    side->clearWarnings();
    bool infeasible = false;
    if (lp->status == "added") {
      substitute_fixed_vars(*side);
      oldflatzinc(*side);
      extract(senv, st, *lp, infeasible);
    }
    lp->excludedExpressions = st.excludedExpressions;
    lp->excludedDefinitions = st.excludedDefinitions;
    lp->unlinkedVariables = st.unlinkedVariables;
    if (st.misplacedAnnotations > 0) {
      env.envi().addWarning("lp_relax: " + std::to_string(st.misplacedAnnotations) +
                            " lp_include/lp_exclude annotation(s) on expressions that are not "
                            "constraints have no effect (first at " + st.firstMisplaced +
                            "); annotate a parenthesised constraint: (x <= 1) :: lp_exclude");
    }
    if (infeasible) {
      lp->status = "infeasible";
      lp->message = "the linear compilation of the model has a violated constant row";
    }
  } catch (Timeout&) {
    lp->status = "too-large";
    lp->message = outOfTime ? "the LP side compilation took longer than max-side-time=" +
                                  std::to_string(settings.maxSideSeconds) + " s"
                            : "the LP side compilation made more than " +
                                  std::to_string(itemLimit) +
                                  " items (2 x (max-columns + max-nonzeros))";
  } catch (Exception& e) {
    lp->status = "unsupported";
    lp->message = "the LP side compilation failed (" + std::string(e.what()) + ": " + e.msg() + ")";
  }
  if (lp->status == "added") {
    if (lp->rowSense.empty()) {
      lp->status = "empty";
      lp->message = "the LP has no rows";
    } else if (static_cast<long long>(lp->columns.size()) > settings.maxColumns) {
      lp->status = "too-large";
      lp->message = "the LP has " + std::to_string(lp->columns.size()) +
                    " columns, more than max-columns=" + std::to_string(settings.maxColumns);
    } else if (static_cast<long long>(lp->rowCol.size()) > settings.maxNonzeros) {
      lp->status = "too-large";
      lp->message = "the LP has " + std::to_string(lp->rowCol.size()) +
                    " nonzeros, more than max-nonzeros=" + std::to_string(settings.maxNonzeros);
    }
  }
  if (lp->status != "added") {
    env.envi().addWarning("lp_relax: " + lp->message + "; no LP relaxation added");
  }
  lp->seconds =
      std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
  if (!opts.dumpFile.empty()) {
    std::ofstream os(FileUtils::to_path(opts.dumpFile));
    lp->dumpJSON(os);
  }
  if (opts.verbose) {
    lp->summary(log);
    lp->verbose = true;
  }
  return lp;
}

// ---------------------------------------------------------------------------------------------
// The target compilation

void lp_relax_add_propagator(Env& env, const std::vector<std::string>& includePaths) {
  Model* m = env.model();
  bool haveBlackbox = false;
  std::unordered_set<Model*> seen;
  std::function<void(Model*)> scan = [&](Model* mod) {
    if (mod == nullptr || !seen.insert(mod).second) {
      return;
    }
    for (Item* it : *mod) {
      if (auto* inc = it->dynamicCast<IncludeI>()) {
        if (inc->m() != nullptr) {
          if (inc->m()->filepath().endsWith("experimental/blackbox.mzn")) {
            haveBlackbox = true;
          }
          scan(inc->m());
        }
      }
    }
  };
  scan(m);
  std::string text;
  if (!haveBlackbox) {
    text += "include \"experimental/blackbox.mzn\";\n";
  }
  text += "include \"lp_relax_propagator.mzn\";\n";
  Model* incModel = parse_from_string(env, text, "mzn_lp_relax_include.mzn", includePaths, false,
                                      true, false, false, std::cerr);
  // An empty file path makes change_library (multi-pass compilation) copy the includes inside
  incModel->setFilepath("");
  auto inc = make<IncludeI>(Location().introduce(), ASTString("mzn_lp_relax_include.mzn"));
  inc->m(incModel);
  incModel->setParent(m);
  m->addItem(inc);
}

namespace {
/// The flat variables that the plain compilation's optimiser removes as dead. A variable is dead
/// when it is not an output and every item that uses it is one of its own definitions or a
/// definition of another dead variable. A definition is a constraint annotated defines_var, or,
/// before the model becomes FlatZinc, the right-hand side of the variable's declaration. Removing
/// a definition can leave a variable it mentions without uses, so this is a cascade: in
/// `b[2] = (b[1] \/ y >= 8)` with b[2] unused, b[1] dies with b[2]'s definition.
class DeadVariables {
public:
  explicit DeadVariables(EnvI& env) : _env(env) {
    for (Item* it : *env.flat()) {
      if (it->removed()) {
        continue;
      }
      if (auto* vdi = it->dynamicCast<VarDeclI>()) {
        Expression* rhs = vdi->e()->e();
        if (rhs != nullptr && vdi->e()->type().dim() == 0 && !Expression::isa<ArrayLit>(rhs) &&
            !Expression::isa<SetLit>(rhs)) {
          _declarations[vdi->e()->id()->decl()] = vdi;
        }
        continue;
      }
      auto* ci = it->dynamicCast<ConstraintI>();
      if (ci == nullptr) {
        continue;
      }
      auto* c = Expression::dynamicCast<Call>(ci->e());
      if (c == nullptr) {
        continue;
      }
      for (Expression* a : Expression::ann(c)) {
        auto* dv = Expression::dynamicCast<Call>(a);
        if (dv != nullptr && dv->id() == env.constants.ann.defines_var && dv->argCount() == 1) {
          if (VarDecl* y = canonical(dv->arg(0))) {
            _definedBy[ci] = y;
            _definitions[y].push_back(ci);
          }
        }
      }
    }
    std::vector<VarDecl*> queue;
    queue.reserve(_definitions.size() + _declarations.size());
    for (auto& entry : _definitions) {
      queue.push_back(entry.first);
    }
    for (auto& entry : _declarations) {
      queue.push_back(entry.first);
    }
    while (!queue.empty()) {
      VarDecl* y = queue.back();
      queue.pop_back();
      if (_dead.count(y) != 0 || !unused(y)) {
        continue;
      }
      _dead.insert(y);
      auto decl = _declarations.find(y);
      if (decl != _declarations.end()) {
        _removed.insert(decl->second);
        mentioned(decl->second->e()->e(), queue);
      }
      auto defs = _definitions.find(y);
      if (defs != _definitions.end()) {
        for (ConstraintI* ci : defs->second) {
          _removed.insert(ci);
          mentioned(ci->e(), queue);
        }
      }
    }
  }

  /// Whether the flat declaration \a vd is dead
  bool operator()(VarDecl* vd) {
    VarDecl* v = vd->id()->decl();
    return _dead.count(v) != 0 || unused(v);
  }

private:
  EnvI& _env;
  std::unordered_map<ConstraintI*, VarDecl*> _definedBy;
  std::unordered_map<VarDecl*, std::vector<ConstraintI*>> _definitions;
  std::unordered_map<VarDecl*, VarDeclI*> _declarations;  // those with a defining right-hand side
  std::unordered_set<VarDecl*> _dead;
  std::unordered_set<Item*> _removed;

  static VarDecl* canonical(Expression* e) {
    auto* id = Expression::dynamicCast<Id>(e);
    if (id == nullptr || id->decl() == nullptr) {
      return nullptr;
    }
    return id->decl()->id()->decl();
  }

  /// Whether \a v has no use but its own definitions and removed items, as usages() counts
  /// them: through the array and set literals that hold it
  bool unused(VarDecl* v) {
    bool output = false;
    bool used = false;
    std::function<void(VarDecl*)> visit = [&](VarDecl* d) {
      output = output || Expression::ann(d).contains(_env.constants.ann.output_var) ||
               Expression::ann(d).containsCall(_env.constants.ann.output_array);
      auto items = _env.varOccurrences.itemMap.find(d->id()->decl()->id());
      if (!items.first) {
        return;
      }
      for (Item* i : *items.second) {
        if (used || output) {
          return;
        }
        auto* vdi = i->dynamicCast<VarDeclI>();
        if (vdi != nullptr && vdi->e() != nullptr && vdi->e()->e() != nullptr &&
            (Expression::isa<ArrayLit>(vdi->e()->e()) || Expression::isa<SetLit>(vdi->e()->e()))) {
          visit(vdi->e());
          continue;
        }
        if (_removed.count(i) != 0) {
          continue;
        }
        auto* ci = i->dynamicCast<ConstraintI>();
        auto def = ci == nullptr ? _definedBy.end() : _definedBy.find(ci);
        if (def == _definedBy.end() || def->second != v) {
          used = true;
        }
      }
    };
    visit(v);
    return !output && !used;
  }

  /// Queue the variables that \a e mentions, directly or through an array literal
  void mentioned(Expression* e, std::vector<VarDecl*>& queue) {
    class Mentions : public EVisitor {
    public:
      std::vector<VarDecl*>& q;
      explicit Mentions(std::vector<VarDecl*>& q0) : q(q0) {}
      void vId(const Id* id) {
        VarDecl* d = id->decl() == nullptr ? nullptr : id->decl()->id()->decl();
        if (d == nullptr) {
          return;
        }
        if (d->e() != nullptr && Expression::isa<ArrayLit>(d->e())) {
          auto* al = Expression::cast<ArrayLit>(d->e());
          for (unsigned int k = 0; k < al->size(); ++k) {
            if (auto* x = Expression::dynamicCast<Id>((*al)[k])) {
              if (x->decl() != nullptr) {
                q.push_back(x->decl()->id()->decl());
              }
            }
          }
        } else if (Expression::type(d).isvar()) {
          q.push_back(d);
        }
      }
    } m(queue);
    top_down(m, e);
  }
};

/// Whether the CP model uses the flat variable \a x only to define it, directly or through other
/// dead variables (DeadVariables). The plain compilation removes such a variable with its
/// definition, so a link to it would keep both in the CP model and change it.
///
/// A Boolean whose definition flatten.cpp defers (a let right-hand side) counts as unused too
/// when nothing mentions it: the output model computes it, and a link would flatten its
/// definition into the CP model. Where that definition is in the CP model anyway (common
/// subexpression elimination shares it with a constraint), or where the plain compilation keeps
/// a variable for another reason (its domain is tighter than its definition), the skip costs only
/// the link: the LP keeps the variable as an unlinked column, with its definition and its static
/// bounds.
bool unused_in_cp_model(EnvI& env, DeadVariables& dead, Expression* x) {
  auto* id = Expression::dynamicCast<Id>(x);
  if (id == nullptr || id->decl() == nullptr) {
    return false;
  }
  // An alias (x = y) stands for y, which carries the usages; the aliases on the chain must
  // have none of their own
  VarDecl* vd = id->decl();
  for (;;) {
    auto* alias = vd->e() == nullptr ? nullptr : Expression::dynamicCast<Id>(vd->e());
    if (alias == nullptr || alias->decl() == nullptr) {
      return dead(vd);
    }
    auto [count, output] = env.varOccurrences.usages(vd);
    if (output || count > 0) {
      return false;
    }
    vd = alias->decl();
  }
}
}  // namespace

void lp_relax_inject(EnvI& env, const LPRelaxation& lp) {
  // Top-level declarations by name
  std::unordered_map<std::string, VarDecl*> decls;
  for (Item* it : *env.model) {
    if (auto* vdi = it->dynamicCast<VarDeclI>()) {
      if (!vdi->removed() && vdi->e()->id()->idn() == -1) {
        decls.emplace(std::string(vdi->e()->id()->v().c_str()), vdi->e());
      }
    }
  }
  auto& mut = const_cast<LPRelaxation&>(lp);  // only the injection statistic changes
  mut.injectionSkipped = 0;
  mut.unusedLinks = 0;

  std::unique_ptr<DeadVariables> dead;  // built on the first link that needs it
  std::vector<Ref<Expression>> cols;
  std::vector<int> linkCols;  // 1-based LP columns of the variables in cols
  for (const auto& link : lp.links) {
    auto it = decls.find(link.name);
    if (it == decls.end() || it->second->flat() == nullptr) {
      mut.injectionSkipped++;
      continue;
    }
    VarDecl* vd = it->second;
    Type ty = vd->type();
    bool isBool = ty.bt() == Type::BT_BOOL;
    if (isBool != link.isBool || (ty.dim() == 0) != (link.index < 0) ||
        (ty.bt() != Type::BT_INT && ty.bt() != Type::BT_BOOL)) {
      mut.injectionSkipped++;
      continue;
    }
    Ref<Expression> x;
    if (link.index < 0) {
      x = vd->flat()->id();
    } else {
      auto* al = Expression::dynamicCast<ArrayLit>(follow_id(vd->flat()->id()));
      if (al == nullptr || static_cast<int>(al->size()) <= link.index) {
        mut.injectionSkipped++;
        continue;
      }
      x = (*al)[link.index];
    }
    if (!lp.settings.linkUnused && !Expression::type(x).isPar() &&
        unused_in_cp_model(env, dead ? *dead : *(dead = std::make_unique<DeadVariables>(env)),
                           x.get())) {
      if (lp.verbose) {
        std::cerr << "lp_relax: not linked, unused in the CP model: " << link.name;
        if (link.index >= 0) {
          std::cerr << "[" << link.index + 1 << "]";
        }
        std::cerr << "\n";
      }
      mut.unusedLinks++;
      continue;
    }
    if (Expression::type(x).isPar()) {
      x = IntLit::a(isBool ? (eval_bool(env, x) ? 1 : 0) : eval_int(env, x));
    } else if (isBool) {
      Ref<Call> c = Call::a(Location().introduce(), env.constants.ids.bool2int, {x.get()});
      c->type(Type::varint());
      c->decl(env.model->matchFn(env, c, false));
      x = c;
    }
    cols.push_back(x);
    linkCols.push_back(link.column + 1);
  }
  if (lp.sense == "sat" && cols.empty()) {
    mut.status = "no-links";
    mut.message = "no top-level variable is linked to the LP";
    env.addWarning("lp_relax: " + mut.message + "; no propagator added");
    return;
  }

  // The objective: the flat objective variable, or 0 for satisfaction problems
  Ref<Expression> z = IntLit::a(0);
  std::string sense = lp.sense;
  SolveI* si = env.flat()->solveItem();
  if (sense != "sat") {
    if (si == nullptr || si->st() == SolveI::ST_SAT || !Expression::type(si->e()).isint()) {
      sense = "sat";
    } else {
      z = si->e();
    }
  }
  std::vector<std::pair<int, long long>> objective = lp.objective;
  if (sense == "sat") {
    objective.clear();
  }
  bool rcf = lp.settings.rcf && sense != "sat";
  if (rcf && static_cast<long long>(cols.size()) > lp.settings.maxRcfLinks) {
    rcf = false;
    env.addWarning("lp_relax: " + std::to_string(cols.size()) +
                   " linked variables, more than max-rcf-links=" +
                   std::to_string(lp.settings.maxRcfLinks) +
                   "; the propagator bounds the objective without reduced-cost fixing");
  }
  mut.injectedLinks = static_cast<int>(cols.size());
  mut.injectedRcf = rcf;

  // The fzn_init arguments (software/lp-relax/README.md)
  auto join = [](const auto& v, auto f) {
    std::string s;
    for (size_t i = 0; i < v.size(); ++i) {
      if (i > 0) {
        s += ',';
      }
      s += f(v[i]);
    }
    return s;
  };
  std::vector<std::string> args;
  args.emplace_back("lp_relax/1");
  {
    std::vector<std::string> o;
    for (const auto& p : lp.settings.propagatorOptions) {
      o.push_back(p);
    }
    o.emplace_back(rcf ? "rcf" : "bound");
    args.push_back(join(o, [](const std::string& s) { return s; }));
  }
  args.push_back(sense);
  args.push_back(std::to_string(lp.columns.size()));
  args.push_back(join(lp.columns, [](const LPRelaxation::Column& c) {
    return c.lbInf ? std::string("-inf") : std::to_string(c.lb);
  }));
  args.push_back(join(lp.columns, [](const LPRelaxation::Column& c) {
    return c.ubInf ? std::string("inf") : std::to_string(c.ub);
  }));
  {
    std::string kinds;
    for (const auto& c : lp.columns) {
      kinds += c.kind;
    }
    args.push_back(kinds);
  }
  args.push_back(join(objective, [](const std::pair<int, long long>& t) {
    return std::to_string(t.first + 1) + ":" + std::to_string(t.second);
  }));
  args.push_back(std::to_string(lp.objectiveOffset));
  args.emplace_back(lp.rowSense.begin(), lp.rowSense.end());
  args.push_back(join(lp.rhs, [](long long v) { return std::to_string(v); }));
  args.push_back(join(lp.rowStart, [](int v) { return std::to_string(v); }));
  args.push_back(join(lp.rowCol, [](int v) { return std::to_string(v + 1); }));
  args.push_back(join(lp.rowCoef, [](long long v) { return std::to_string(v); }));
  args.push_back(join(linkCols, [](int v) { return std::to_string(v); }));

  // The reason blueprint, as lp_reason in lp-relaxation/models/lp_bb.mzn: variable 1 is z,
  // variables 2 .. L + 1 the linked columns. The change of z cites both bounds of every linked
  // column; with rcf each column's change also cites them and the incumbent bound of z. For
  // satisfaction problems z is fixed, and failure is a change of z.
  const int PR_LB = 1;
  const int PR_UB = 2;
  int nl = static_cast<int>(cols.size());
  bool maximise = sense == "max";
  int incumbent = maximise ? PR_LB : PR_UB;
  std::vector<long long> reason;
  auto allColumns = [&](std::vector<long long>& lits) {
    for (int j = 2; j <= nl + 1; ++j) {
      lits.push_back(j);
      lits.push_back(PR_LB);
      lits.push_back(j);
      lits.push_back(PR_UB);
    }
  };
  for (int k = 1; k <= nl + 1; ++k) {
    reason.push_back(k);
    for (int changed : {PR_LB, PR_UB}) {
      std::vector<long long> lits;
      if (k == 1) {
        if (sense == "sat" || changed != incumbent) {
          allColumns(lits);
        }
      } else if (rcf) {
        allColumns(lits);
        lits.push_back(1);
        lits.push_back(incumbent);
      }
      reason.push_back(static_cast<long long>(lits.size() / 2));
      reason.insert(reason.end(), lits.begin(), lits.end());
    }
  }

  // mzn_lp_relaxation(z, cols, args, reason, library)
  auto colsAl = make<ArrayLit>(Location().introduce(), raw(cols));
  Expression::type(colsAl, Type::varint(1));
  std::vector<Ref<Expression>> argLits;
  for (const auto& a : args) {
    auto sl = make<StringLit>(Location().introduce(), a);
    argLits.emplace_back(sl);
  }
  auto argsAl = make<ArrayLit>(Location().introduce(), raw(argLits));
  Expression::type(argsAl, Type::parstring(1));
  std::vector<Ref<Expression>> reasonLits;
  reasonLits.reserve(reason.size());
  for (long long v : reason) {
    reasonLits.emplace_back(IntLit::a(v));
  }
  auto reasonAl = make<ArrayLit>(Location().introduce(), raw(reasonLits));
  Expression::type(reasonAl, Type::parint(1));
  auto lib = make<StringLit>(Location().introduce(), lp.library);
  Ref<Call> call = Call::a(Location().introduce(), ASTString("mzn_lp_relaxation"),
                           {z.get(), colsAl.get(), argsAl.get(), reasonAl.get(), lib.get()});
  call->type(Type::varbool());
  FunctionI* decl = env.model->matchFn(env, call, false);
  if (decl == nullptr) {
    throw InternalError("lp_relax: mzn_lp_relaxation is not defined (stdlib_lp_relax.mzn)");
  }
  call->decl(decl);

  // A linked Boolean b is passed as bool2int(b), a use of b in a mixed context. Left alone, that
  // context would make the deferred definition of b a full reification where the plain model has
  // a half reification, and the CP model would no longer be the plain one plus the propagator.
  // So the context annotations of the flat Booleans are restored afterwards. This is sound: the
  // LP relaxes the model's meaning, in which b equals its definition, and a half-reified CP model
  // only admits extra values of b that change no output or objective, so the LP removes no
  // solution of the model.
  std::vector<std::pair<VarDecl*, Id*>> contexts;
  for (Item* it : *env.flat()) {
    if (auto* vdi = it->dynamicCast<VarDeclI>()) {
      VarDecl* vd = vdi->e();
      if (!vdi->removed() && vd->type().isvar() && vd->type().bt() == Type::BT_BOOL) {
        auto [c, annotated] = env.annToCtx(vd);
        contexts.emplace_back(vd, annotated ? env.ctxToAnn(c) : nullptr);
      }
    }
  }
  (void)flat_exp(env, Ctx(), call, env.constants.varTrue, env.constants.varTrue);
  for (auto& [vd, ann] : contexts) {
    for (Id* c : {env.constants.ctx.root, env.constants.ctx.pos, env.constants.ctx.neg,
                  env.constants.ctx.mix}) {
      Expression::ann(vd).remove(c);
    }
    if (ann != nullptr) {
      Expression::addAnnotation(vd, ann);
    }
  }
}

void lp_relax_strip_annotations(EnvI& env, Expression* e) {
  Annotation& ann = Expression::ann(e);
  if (ann.isEmpty()) {
    return;
  }
  std::vector<Expression*> remove;
  for (auto* a : ann) {
    if (auto* id = Expression::dynamicCast<Id>(a)) {
      if (id->v() == env.constants.ann.lp_include || id->v() == env.constants.ann.lp_exclude ||
          id->v() == env.constants.ann.lp_link) {
        remove.push_back(a);
      }
    }
  }
  for (auto* a : remove) {
    ann.remove(a);
  }
}

// ---------------------------------------------------------------------------------------------
// Reporting

void LPRelaxation::dumpJSON(std::ostream& os) const {
  auto bound = [](bool inf, long long v) { return inf ? std::string("null") : std::to_string(v); };
  os << "{\n  \"status\": \"" << status << "\",\n  \"message\": \"" << json_escape(message)
     << "\",\n  \"sense\": \"" << sense << "\",\n";
  os << "  \"settings\": {\"default\": \"" << (settings.defaultInclude ? "include" : "exclude")
     << "\", \"link\": \"" << (settings.linkAnnotatedOnly ? "annotated" : "all")
     << "\", \"rcf\": " << (settings.rcf ? "true" : "false") << ", \"propagator\": [";
  for (size_t i = 0; i < settings.propagatorOptions.size(); ++i) {
    os << (i > 0 ? ", " : "") << '"' << json_escape(settings.propagatorOptions[i]) << '"';
  }
  os << "]},\n";
  os << "  \"columns\": [\n";
  for (size_t j = 0; j < columns.size(); ++j) {
    const auto& c = columns[j];
    os << "    {\"name\": \"" << json_escape(c.name) << "\", \"lb\": " << bound(c.lbInf, c.lb)
       << ", \"ub\": " << bound(c.ubInf, c.ub) << ", \"kind\": \"" << c.kind << '"';
    if (settings.attribute) {
      os << ", \"path\": \"" << json_escape(c.path) << '"';
    }
    os << "}"
       << (j + 1 < columns.size() ? "," : "") << '\n';
  }
  os << "  ],\n  \"objective\": [";
  for (size_t i = 0; i < objective.size(); ++i) {
    os << (i > 0 ? ", " : "") << '[' << objective[i].first << ", " << objective[i].second << ']';
  }
  os << "],\n  \"objective_offset\": " << objectiveOffset << ",\n  \"rows\": [\n";
  for (size_t i = 0; i < rowSense.size(); ++i) {
    os << "    {\"sense\": \"" << rowSense[i] << "\", \"rhs\": " << rhs[i] << ", \"terms\": [";
    for (int k = rowStart[i]; k < rowStart[i + 1]; ++k) {
      os << (k > rowStart[i] ? ", " : "") << '[' << rowCol[k] << ", " << rowCoef[k] << ']';
    }
    os << "], \"origin\": \"" << json_escape(rowOrigin[i]) << '"';
    if (settings.attribute) {
      os << ", \"path\": \"" << json_escape(rowPath[i]) << '"';
    }
    os << "}"
       << (i + 1 < rowSense.size() ? "," : "") << '\n';
  }
  os << "  ],\n  \"links\": [\n";
  for (size_t i = 0; i < links.size(); ++i) {
    const auto& l = links[i];
    os << "    {\"name\": \"" << json_escape(l.name) << "\", \"index\": " << l.index
       << ", \"column\": " << l.column << ", \"bool\": " << (l.isBool ? "true" : "false") << "}"
       << (i + 1 < links.size() ? "," : "") << '\n';
  }
  os << "  ],\n  \"dropped_constraints\": {";
  bool first = true;
  for (const auto& d : droppedConstraints) {
    os << (first ? "" : ", ") << '"' << json_escape(d.first) << "\": " << d.second;
    first = false;
  }
  os << "},\n  \"stats\": {\"dropped_rows\": " << droppedRows << ", \"scaled_rows\": " << scaledRows
     << ", \"excluded_expressions\": " << excludedExpressions
     << ", \"excluded_definitions\": " << excludedDefinitions
     << ", \"unlinked_variables\": " << unlinkedVariables << ", \"excluded_rows\": " << excludedRows
     << ", \"seconds\": " << seconds
     << "}\n}\n";
}

void LPRelaxation::summary(std::ostream& os) const {
  if (status != "added") {
    os << "% lp_relax: " << status << ": " << message << '\n';
  }
  os << "% lp_relax: " << columns.size() << " columns, " << rowSense.size() << " rows, "
     << links.size() << " links, sense " << sense << ", " << seconds << " s\n";
  os << "% lp_relax: " << excludedExpressions << " excluded expressions, " << excludedDefinitions
     << " excluded definitions, " << unlinkedVariables << " unlinked variables, " << droppedRows
     << " inexact rows, " << scaledRows << " scaled rows, " << excludedRows
     << " rows left out by call\n";
  for (const auto& d : droppedConstraints) {
    os << "% lp_relax: dropped " << d.second << " x " << d.first << '\n';
  }
}

}  // namespace MiniZinc
