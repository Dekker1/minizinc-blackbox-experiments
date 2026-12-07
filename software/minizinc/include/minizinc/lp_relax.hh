/* -*- mode: C++; c-basic-offset: 2; indent-tabs-mode: nil -*- */

/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

// Automatic LP relaxation (local research extension).
//
// When enabled, the compiler first compiles the model a second time, in a
// separate environment, with the linear library ("the LP side compilation").
// It records, for every top-level integer and Boolean variable of the model,
// which flat variable of the linear model it became, extracts the LP from the
// linear FlatZinc (rows, columns, bounds, objective), and then discards that
// environment. The ordinary compilation for the target solver runs unchanged,
// except that once the top-level items are flattened and the output model is
// built, one call `mzn_lp_relaxation(...)` (std/stdlib/stdlib_lp_relax.mzn) is
// flattened on top: a blackbox bounds propagator over the objective and the CP
// variables that correspond to LP columns ("links"), carrying the LP as
// strings. A variable that the CP model uses only to define it gets no link
// (lp_relax_inject), since the link would keep it in the CP model; so the CP
// model is the plain one plus the propagator.
//
// Soundness rests on three facts. The linear library's model has exactly the
// integer solutions of the original model (projected on the original
// variables), so its LP relaxation is a relaxation of every subproblem once
// the linked columns get the solver's current bounds. Leaving constraints out
// (lp_exclude, default=exclude, unsupported FlatZinc constraints) only removes
// rows, which weakens the relaxation. A link joins a CP variable and an LP
// column only when both are the same top-level declaration (by name and flat
// array position) of the same model.

#pragma once

#include <minizinc/flatten.hh>

#include <map>
#include <memory>
#include <ostream>
#include <string>
#include <vector>

namespace MiniZinc {

class Env;
class EnvI;
class Model;
class Expression;
class VarDecl;
struct CompilePassFlags;
struct Ctx;
struct EE;

/// Options of the automatic LP relaxation, from the command line and the solve annotation
struct LPRelaxOptions {
  /// Forced on (--lp-relax) or off (--no-lp-relax); otherwise decided by the solve annotation
  enum class Force { NONE, ON, OFF } force = Force::NONE;
  /// Command-line option string (same syntax as the annotation's), applied after the annotation's
  std::string cmdline;
  /// Library to load instead of the installed liblp_relax ("" for the installed one)
  std::string library;
  /// Write the extracted LP as JSON to this file
  std::string dumpFile;
  /// Print a summary of the side compilation
  bool verbose = false;
};

/// The settings in effect, after combining the annotation and the command line
struct LPRelaxSettings {
  bool defaultInclude = true;
  bool linkAnnotatedOnly = false;
  /// Also link variables that the CP model uses only to define them (option link-unused). By
  /// default they are skipped, since linking them keeps them, and their definitions, in the CP
  /// model, which the plain compilation would remove. A diagnostic: it changes the CP model.
  bool linkUnused = false;
  /// Options passed through to the propagator (rcf|bound, warm|cold, reuse|fresh, scale=k, ...)
  std::vector<std::string> propagatorOptions;
  bool rcf = true;
  /// Size limits. An LP with more columns or nonzeros is not added (status "too-large"). With
  /// more linked columns than maxRcfLinks the propagator only bounds the objective: the reason
  /// blueprint of reduced-cost fixing cites every linked column for every linked column, so it
  /// has about 4 L^2 entries for L links.
  long long maxColumns = 20000;
  long long maxNonzeros = 400000;
  long long maxRcfLinks = 1000;
  /// Budgets of the side compilation, which can explode where the plain one does not (a
  /// time-indexed decomposition, say). Past either, the LP is not added (status "too-large"):
  /// maxSideSeconds of wall time (0: none), or 2 x (maxColumns + maxNonzeros) items in the
  /// side's flat model.
  long long maxSideSeconds = 30;
  /// Record, for the dump, the path (MiniZinc's mzn_path) of the flat constraint behind each row
  /// and of the flat variable behind each column (option attribute): the top-level item, the
  /// global constraints and the linear library predicates that produced it. A diagnostic: it
  /// slows the side compilation.
  bool attribute = false;
  /// Rows by the calls that produced them (options include-calls=f+g and exclude-calls=f+g): a
  /// row whose path passes through a call to one of the named predicates or functions, in the
  /// model or in a library, is in that call's part. With include-calls only those parts are
  /// kept, with exclude-calls they are dropped; the rows of the objective always stay, and a
  /// row of the linear library's domain encoding stays while a kept row uses its variable. For
  /// ablations: exclude-calls=cumulative drops the linearisation of every cumulative.
  std::vector<std::string> includeCalls;
  std::vector<std::string> excludeCalls;
  /// A library of relaxation-only redefinitions, searched before the linear library (option
  /// relax for the standard library's lp_relax/, relax-library=dir for another). The LP needs
  /// only to be a relaxation, not an exact MIP model, so such a library can replace a global's
  /// linearisation by implied rows (an energy bound for cumulative, say) or by none.
  std::string relaxLibrary;
  /// Whether the side compilation records paths: for the dump, or to select rows by call
  bool wantPaths() const { return attribute || !includeCalls.empty() || !excludeCalls.empty(); }
};

/// The extracted LP relaxation, ready to be injected into the target compilation
struct LPRelaxation {
  LPRelaxSettings settings;
  std::string library;
  /// "max", "min" or "sat"
  std::string sense = "sat";

  /// Columns: static bounds (possibly infinite) and kind ('I' or 'C')
  struct Column {
    long long lb = 0;
    long long ub = 0;
    bool lbInf = true;
    bool ubInf = true;
    char kind = 'I';
    std::string name;  // flat name, for the dump
    std::string path;  // with attribute: the path of its flat variable, for the dump
  };
  std::vector<Column> columns;

  /// Objective: sparse (0-based column, coefficient) plus offset
  std::vector<std::pair<int, long long>> objective;
  long long objectiveOffset = 0;

  /// Rows in CSR form; columns 0-based
  std::vector<char> rowSense;
  std::vector<long long> rhs;
  std::vector<int> rowStart{0};
  std::vector<int> rowCol;
  std::vector<long long> rowCoef;
  /// Source constraint of each row (FlatZinc constraint name and mzn_constraint_name), for the dump
  std::vector<std::string> rowOrigin;
  /// With attribute (or a selection by call): the path of each row's flat constraint
  std::vector<std::string> rowPath;

  /// A link: element `index` (0-based position in the flat array, -1 for a scalar) of the
  /// top-level variable `name` corresponds to LP column `column`
  struct Link {
    std::string name;
    int index = -1;
    int column = -1;
    bool isBool = false;
  };
  std::vector<Link> links;

  /// Bookkeeping for the summary and the dump
  std::map<std::string, int> droppedConstraints;  // by FlatZinc name
  int droppedRows = 0;                            // rows not representable exactly
  int scaledRows = 0;                             // float rows scaled to integers
  int excludedExpressions = 0;                    // lp_exclude / default=exclude replacements
  int excludedDefinitions = 0;                    // definitions dropped by lp_exclude
  int unlinkedVariables = 0;  // top-level variables (elements) without a column
  int excludedRows = 0;       // rows left out by include-calls / exclude-calls
  double seconds = 0;

  /// What happened: "added" (the final compilation adds the propagator), "unsupported" (the
  /// side compilation failed), "unsat" (the linear compilation is unsatisfiable), "infeasible"
  /// (a constant row is violated), "empty" (no rows), "too-large" (over a size limit), or, set by
  /// the injection, "no-links" (a satisfaction problem without linked variables)
  std::string status = "added";
  /// Why the LP was not added, for the warning and the statistics
  std::string message;

  /// Filled in by the injection: links that the target compilation could not use, links used,
  /// and whether the propagator does reduced-cost fixing
  int injectionSkipped = 0;
  /// Links dropped because the CP model uses the variable only to define it (see inject)
  int unusedLinks = 0;
  /// Print the links skipped as unused to std::cerr when injecting (--lp-relax-verbose)
  bool verbose = false;
  int injectedLinks = -1;
  bool injectedRcf = false;

  void dumpJSON(std::ostream& os) const;
  void summary(std::ostream& os) const;
};

/// Side-compilation state, owned by the LP side environment's EnvI
struct LPRelaxPassState {
  LPRelaxSettings settings;
  /// Whether the expression being flattened is in the LP: true for definitions and the solve
  /// item, settings.defaultInclude at the root of a constraint item
  bool include = true;
  /// Library prefixes: declarations from files below these are not the model's
  std::vector<std::string> libraryDirs;
  /// The relaxation library (if any) and the linear library: a row's route is its first call
  /// from one of these
  std::vector<std::string> lpLibraries;
  /// Recorded links: (name, index, flat expression of the column, isBool)
  struct Recorded {
    std::string name;
    int index;
    Ref<Expression> e;
    bool isBool;
  };
  std::vector<Recorded> recorded;
  int excludedExpressions = 0;
  int excludedDefinitions = 0;
  int unlinkedVariables = 0;
  /// lp_include / lp_exclude found on expressions that are not constraints (they have no effect)
  int misplacedAnnotations = 0;
  std::string firstMisplaced;
};

/// Whether the automatic LP relaxation is enabled for model \a m: --lp-relax, or a solve
/// annotation lp_relax / lp_relax(...) without --no-lp-relax. Also strips the solve annotation
/// from \a m (it never reaches the FlatZinc), returning its option string in \a annOptions.
bool lp_relax_requested(EnvI& env, Model* m, const LPRelaxOptions& opts, std::string& annOptions);

/// Combine the annotation's and the command line's option strings. Throws on unknown options.
LPRelaxSettings lp_relax_settings(const std::string& annOptions, const std::string& cmdline);

/// Run the LP side compilation of the model in \a env with the linear library at \a linearLib
/// and extract its LP relaxation.
std::shared_ptr<LPRelaxation> lp_relax_build(Env& env, std::vector<std::string> includePaths,
                                             const std::vector<std::string>& libraryDirs,
                                             const std::string& linearLib,
                                             const CompilePassFlags& cflags,
                                             const FlatteningOptions& fopts,
                                             const LPRelaxSettings& settings,
                                             const LPRelaxOptions& opts, std::ostream& log);

/// Include lp_relax_propagator.mzn (and experimental/blackbox.mzn, unless the model already
/// includes it) into the parsed model of \a env, searching \a includePaths (the solver library
/// first). Called after lp_relax_build, before the target compilation.
void lp_relax_add_propagator(Env& env, const std::vector<std::string>& includePaths);

/// In the side compilation: called by flatten() after the top-level items, records the links
void lp_relax_record_links(EnvI& env);

/// In the target compilation: called by flatten() after the top-level items, flattens the
/// propagator call
void lp_relax_inject(EnvI& env, const LPRelaxation& lp);

/// In the side compilation: called by flat_exp. If \a e is a constraint that is not in the LP,
/// replaces it (by true in root context, by a fresh Boolean elsewhere), sets \a ret and returns
/// true. Otherwise updates the include state for the subexpressions of \a e (restored by the
/// returned guard value through \a saved) and returns false.
bool lp_relax_filter(EnvI& env, const Ctx& ctx, Expression* e, VarDecl* r, VarDecl* b, EE& ret,
                     int& saved);

/// Remove the LP relaxation annotations (lp_include, lp_exclude, lp_link) from \a e
void lp_relax_strip_annotations(EnvI& env, Expression* e);

}  // namespace MiniZinc
