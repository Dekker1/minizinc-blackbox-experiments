/* -*- mode: C++; c-basic-offset: 2; indent-tabs-mode: nil -*- */

/*
 *  Main authors:
 *     Guido Tack <guido.tack@monash.edu>
 *  Ported to MiniZinc 2.11 for minizinc-blackbox-experiments.
 */

/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

#pragma once

#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace MiniZinc {

class Env;
class FunctionI;

/// Evaluate a MiniZinc function from C++. The model must define
///
///   function tuple(array[int] of int, array[int] of float):
///     main(array[int] of int: x, array[int] of float: y)
///
/// which is called, with fixed arguments, on every eval().
class MznEvaluator {
public:
  /// The parameter and return type of main
  using params_t = std::pair<std::vector<long long>, std::vector<double>>;

  /// \a stdlibDir is the share/minizinc directory. The default is the one of the
  /// MiniZinc installation this library was built against.
  explicit MznEvaluator(std::string stdlibDir = "");
  ~MznEvaluator();
  MznEvaluator(const MznEvaluator&) = delete;
  MznEvaluator& operator=(const MznEvaluator&) = delete;

  /// Load the model with the main function from a file
  void loadModel(const std::string& filename);
  /// Load the model with the main function from a string
  void loadModelString(const std::string& textModel,
                       const std::string& textModelName = std::string("model.mzn"));

  /// Evaluate main on \a params
  params_t eval(const params_t& params);

private:
  void load(const std::vector<std::string>& filenames, const std::string& textModel,
            const std::string& textModelName);

  std::string _stdlibDir;
  std::unique_ptr<Env> _env;
  FunctionI* _decl = nullptr;
};

}  // namespace MiniZinc
