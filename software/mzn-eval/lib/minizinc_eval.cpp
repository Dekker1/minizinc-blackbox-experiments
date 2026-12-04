/* -*- mode: C++; c-basic-offset: 2; indent-tabs-mode: nil -*- */

/*
 *  Main authors:
 *     Guido Tack <guido.tack@monash.edu>
 *  Ported to MiniZinc 2.11 for minizinc-blackbox-experiments.
 */

/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

#include <minizinc/builtins.hh>
#include <minizinc/eval_par.hh>
#include <minizinc/exception.hh>
#include <minizinc/file_utils.hh>
#include <minizinc/flatten_internal.hh>
#include <minizinc/minizinc_eval.hh>
#include <minizinc/model.hh>
#include <minizinc/parser.hh>
#include <minizinc/typecheck.hh>

#include <sstream>

namespace MiniZinc {

MznEvaluator::MznEvaluator(std::string stdlibDir)
    : _stdlibDir(stdlibDir.empty() ? FileUtils::share_directory() : std::move(stdlibDir)) {}

MznEvaluator::~MznEvaluator() = default;

void MznEvaluator::load(const std::vector<std::string>& filenames, const std::string& textModel,
                        const std::string& textModelName) {
  std::vector<std::string> includePaths{_stdlibDir + "/std/"};
  for (const auto& includePath : includePaths) {
    if (!FileUtils::directory_exists(includePath)) {
      throw Error("cannot access include directory " + includePath);
    }
  }

  _env = std::make_unique<Env>();
  std::stringstream errstream;
  Model* model = parse(*_env, filenames, {}, textModel, textModelName, includePaths,
                       /*checkGlobalOverrides=*/false, /*isFlatZinc=*/false,
                       /*ignoreStdlib=*/false, /*parseDocComments=*/false, /*verbose=*/false,
                       errstream);
  if (model == nullptr) {
    throw Error(errstream.str());
  }
  _env->model(model);
  std::vector<TypeError> typeErrors;
  typecheck(*_env, model, typeErrors, false, false);
  if (!typeErrors.empty()) {
    throw MultipleErrors<TypeError>(typeErrors);
  }
  register_builtins(*_env);
  _env->model()->checkFnValid(_env->envi(), typeErrors);
  if (!typeErrors.empty()) {
    throw MultipleErrors<TypeError>(typeErrors);
  }

  std::vector<Type> argTypes{Type::parint(1), Type::parfloat(1)};
  _decl = _env->model()->matchFn(_env->envi(), ASTString("main"), argTypes, false);
  if (_decl == nullptr) {
    throw Error("no matching main function found");
  }
  // The two tuple fields are checked by eval(), which casts them to arrays of
  // int and float literals. EnvI::registerTupleType is not public in 2.11.
  Type rt = _decl->ti()->type();
  if (!rt.istuple() || !rt.isPar()) {
    throw Error("return type of main function does not match");
  }
}

void MznEvaluator::loadModel(const std::string& filename) { load({filename}, "", ""); }

void MznEvaluator::loadModelString(const std::string& textModel,
                                   const std::string& textModelName) {
  load({}, textModel, textModelName);
}

MznEvaluator::params_t MznEvaluator::eval(const params_t& params) {
  if (_decl == nullptr) {
    throw Error("MznEvaluator: no model loaded");
  }
  Location loc = Location().introduce();

  std::vector<Ref<Expression>> ints;
  ints.reserve(params.first.size());
  for (long long v : params.first) {
    ints.emplace_back(IntLit::a(IntVal(v)));
  }
  Ref<ArrayLit> intArg = make<ArrayLit>(loc, ints);
  intArg->type(Type::parint(1));

  std::vector<Ref<Expression>> floats;
  floats.reserve(params.second.size());
  for (double v : params.second) {
    floats.emplace_back(FloatLit::a(FloatVal(v)));
  }
  Ref<ArrayLit> floatArg = make<ArrayLit>(loc, floats);
  floatArg->type(Type::parfloat(1));

  // Evaluate the call main(x, y), rather than binding the parameters of main
  // in place: eval_par binds them itself, and leaves the declaration untouched.
  Ref<Call> call = Call::a(loc, _decl->id(), std::vector<Expression*>{intArg, floatArg});
  call->decl(_decl);
  call->type(_decl->ti()->type());
  Ref<Expression> result = eval_par(_env->envi(), call);

  auto* tuple = Expression::cast<ArrayLit>(result.get());
  auto* intRes = Expression::cast<ArrayLit>((*tuple)[0]);
  auto* floatRes = Expression::cast<ArrayLit>((*tuple)[1]);

  params_t ret;
  ret.first.resize(intRes->size());
  ret.second.resize(floatRes->size());
  for (unsigned int i = 0; i < intRes->size(); i++) {
    ret.first[i] = IntLit::v(Expression::cast<IntLit>((*intRes)[i])).toInt();
  }
  for (unsigned int i = 0; i < floatRes->size(); i++) {
    ret.second[i] = FloatLit::v(Expression::cast<FloatLit>((*floatRes)[i])).toDouble();
  }
  return ret;
}

}  // namespace MiniZinc
