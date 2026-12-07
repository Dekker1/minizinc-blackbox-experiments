/* * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * */
/*                                                                       */
/*    This file is part of the HiGHS linear optimization suite           */
/*                                                                       */
/*    Available as open-source under the MIT License                     */
/*                                                                       */
/* * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * */
/**@file lp_data/HighsCallback.h
 * @brief
 */
#ifndef LP_DATA_HIGHSCALLBACK_H_
#define LP_DATA_HIGHSCALLBACK_H_

#include <functional>

// forward declaration to avoid circular dependency
enum class HighsStatus;
class Highs;

#include "lp_data/HStruct.h"
#include "lp_data/HighsCallbackStruct.h"

enum ExternalMipSolutionQueryOrigin {
  kExternalMipSolutionQueryOriginAfterSetup = 0,
  kExternalMipSolutionQueryOriginBeforeDive,
  kExternalMipSolutionQueryOriginEvaluateRootNode0,
  kExternalMipSolutionQueryOriginEvaluateRootNode1,
  kExternalMipSolutionQueryOriginEvaluateRootNode2,
  kExternalMipSolutionQueryOriginEvaluateRootNode3,
  kExternalMipSolutionQueryOriginEvaluateRootNode4
};

/**
 * Struct to handle callback output data
 */
struct HighsCallbackOutput {
  Highs* highs = nullptr;
  HighsLogType log_type;
  double running_time;
  HighsInt simplex_iteration_count;
  HighsInt ipm_iteration_count;
  HighsInt pdlp_iteration_count;
  HighsInt qpasm_iteration_count;
  double objective_function_value;
  int64_t mip_node_count;
  int64_t mip_total_lp_iterations;
  double mip_primal_bound;
  double mip_dual_bound;
  double mip_gap;
  std::vector<double> mip_solution;
  HighsInt cutpool_num_col;
  HighsInt cutpool_num_cut;
  std::vector<HighsInt> cutpool_start;
  std::vector<HighsInt> cutpool_index;
  std::vector<double> cutpool_value;
  std::vector<double> cutpool_lower;
  std::vector<double> cutpool_upper;
  std::vector<double> qp_solution;
  ExternalMipSolutionQueryOrigin external_solution_query_origin;

  operator HighsCallbackDataOut() const;
};

struct HighsCallbackInput {
  Highs* highs = nullptr;
  bool user_interrupt = false;
  bool user_has_solution = false;
  std::vector<double> user_solution;

  HighsStatus setSolution(HighsInt num_entries, const double* value);

  HighsStatus setSolution(HighsInt num_entries, const HighsInt* index,
                          const double* value);

  HighsStatus repairSolution();

  operator HighsCallbackDataIn() const;
  HighsCallbackInput operator=(const HighsCallbackDataIn& data_in);
};

using HighsCallbackFunctionType =
    std::function<void(int, const std::string&, const HighsCallbackOutput*,
                       HighsCallbackInput*, void*)>;

// EXPERIMENTAL: a user bounds propagator over columns of the original model.
//
// Bound references number the bounds of the propagator's columns: 2k is the
// lower and 2k + 1 the upper bound of cols[k]. If reason_start is not empty,
// it has 2 * cols.size() + 1 entries, and the new bound 2k + side depends
// only on the bounds reason_index[reason_start[r]] to
// reason_index[reason_start[r + 1] - 1], with r = 2k + side. Conflict
// analysis then explains each bound change by the values those bounds had
// when the propagator was called, and the propagator is called again only
// when one of them has changed. Without reasons, bound changes are
// unexplained and every bound is watched.
struct HighsUserPropagator {
  std::vector<HighsInt> cols;
  std::vector<HighsInt> reason_start;
  std::vector<HighsInt> reason_index;
  // Derived by Highs::addUserPropagator: the watched bound references, and
  // the first global bound reference of this propagator (the sum of
  // 2 * cols.size() over the propagators before it), which numbers the
  // reasons of its bound changes in the MIP solver.
  std::vector<HighsInt> watched;
  HighsInt ref_offset = 0;
  HighsUserPropagatorFunction function = nullptr;
  void* user_data = nullptr;

  bool explained() const { return !reason_start.empty(); }
};

struct HighsCallback {
  HighsCallback(Highs* highs) : highs(highs) {
    data_out.highs = highs;
    data_in.highs = highs;
    clear();
  }

  // Function pointers cannot be used for Pybind11, so use std::function
  HighsCallbackFunctionType user_callback = nullptr;
  HighsCCallbackType c_callback = nullptr;
  void* user_callback_data = nullptr;
  Highs* highs = nullptr;
  std::vector<HighsBool> active;
  HighsCallbackOutput data_out;
  HighsCallbackInput data_in;
  // User propagators are not callbacks in the sense of active[], and clear()
  // leaves them alone: they belong to the model. They are set with
  // Highs::addUserPropagator and removed with Highs::clearUserPropagators.
  std::vector<HighsUserPropagator> user_propagators;
  bool callbackActive(const int callback_type);
  bool callbackAction(const int callback_type, const std::string& message = "");
  void clearHighsCallbackOutput();
  void clearHighsCallbackInput();
  void clear();
};
#endif /* LP_DATA_HIGHSCALLBACK_H_ */
