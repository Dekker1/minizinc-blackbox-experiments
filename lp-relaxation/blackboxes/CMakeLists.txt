# The LP-relaxation blackbox (lp_core.hpp, lp_bb.cpp, ../models/lp_bb.mzn),
# linked against the pinned HiGHS in the prefix (../../software/install.sh
# highs). With -DLPBB_TESTS=ON it also builds the brute-force unit test, its
# two unsound mutants and the per-call benchmark from ../tests, which
# tests/test_lp_relaxation.py does in a scratch directory.
cmake_minimum_required(VERSION 3.20)
project(lp-relaxation-blackboxes LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(highs 1.16.1 EXACT CONFIG REQUIRED)

add_compile_options(-Wall -Wextra)

add_library(lp_bb SHARED lp_bb.cpp)
target_link_libraries(lp_bb PRIVATE highs::highs)
# Never unload this library, nor libhighs with it. A solver such as Gecode
# unloads a blackbox library with dlclose once the search ends. On Linux,
# that also unmaps libhighs, whose code still runs at exit, and the solver
# crashes with SIGSEGV after it has printed its answer. macOS does not unmap
# it, so the crash shows only on Linux.
if(UNIX AND NOT APPLE)
  target_link_options(lp_bb PRIVATE "LINKER:-z,nodelete")
endif()
install(TARGETS lp_bb LIBRARY DESTINATION lib RUNTIME DESTINATION bin)

option(LPBB_TESTS "Build the unit test, its mutants and the call benchmark" OFF)
if(LPBB_TESTS)
  set(TESTS ${CMAKE_CURRENT_SOURCE_DIR}/../tests)
  add_executable(test_lp ${TESTS}/test_lp.cpp)
  add_executable(bench_calls ${TESTS}/bench_calls.cpp)
  # Two deliberately unsound builds that the unit test must reject.
  add_executable(mutant_flip_sign ${TESTS}/test_lp.cpp)
  target_compile_definitions(mutant_flip_sign PRIVATE LPBB_MUTANT_FLIP_SIGN)
  add_executable(mutant_off_by_one ${TESTS}/test_lp.cpp)
  target_compile_definitions(mutant_off_by_one PRIVATE LPBB_MUTANT_OFF_BY_ONE)
  foreach(t test_lp bench_calls mutant_flip_sign mutant_off_by_one)
    target_include_directories(${t} PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
    target_link_libraries(${t} PRIVATE highs::highs)
  endforeach()
endif()
