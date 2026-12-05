# The transition blackboxes: one bounds propagator per allowed arc (see
# ../models/td-bb-pwl.mzn and td-bb-sine.mzn).
#   tdpwl    arrival function given as integer segments
#   tdsine   arrival function evaluated from seven sine coefficients
# With TRANSITIONS_TESTS=ON it also builds, without installing them, the
# brute-force unit tests and the arrival probes that tests/test_transitions.py
# runs.
cmake_minimum_required(VERSION 3.20)
project(transitions-blackboxes LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
option(TRANSITIONS_TESTS "Build the unit tests and the arrival probes" OFF)

# No floating-point contraction: tdsine must evaluate the sine function bit
# for bit like tdlib.py, which writes the tables of the plain model.
add_compile_options(-Wall -Wextra -Wpedantic -ffp-contract=off)

add_library(tdpwl SHARED tdpwl.cpp)
add_library(tdsine SHARED tdsine.cpp)
install(TARGETS tdpwl tdsine LIBRARY DESTINATION lib RUNTIME DESTINATION bin)

if(TRANSITIONS_TESTS)
  set(tests ${CMAKE_CURRENT_SOURCE_DIR}/../tests)
  add_executable(test_tdpwl ${tests}/test_tdpwl.cpp)
  add_executable(test_tdsine ${tests}/test_tdsine.cpp)
  add_executable(arrival_probe_pwl ${tests}/arrival_probe.cpp)
  target_compile_definitions(arrival_probe_pwl PRIVATE PROBE_PWL)
  add_executable(arrival_probe_sine ${tests}/arrival_probe.cpp)
  target_compile_definitions(arrival_probe_sine PRIVATE PROBE_SINE)
endif()
