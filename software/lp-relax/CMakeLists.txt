# liblp_relax, the general LP-relaxation blackbox (lp_relax_core.hpp,
# lp_relax.cpp), linked against the pinned HiGHS found through
# CMAKE_PREFIX_PATH (software/install.sh highs). With -DLP_RELAX_TESTS=ON it
# also builds the unit test and its unsound mutants from tests/, which
# `make check` runs.
cmake_minimum_required(VERSION 3.20)
project(lp-relax LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release)
endif()

find_package(highs 1.16.1 EXACT CONFIG REQUIRED)

add_compile_options(-Wall -Wextra)

add_library(lp_relax SHARED lp_relax.cpp)
target_link_libraries(lp_relax PRIVATE highs::highs)
# Never unload this library, nor libhighs with it. A solver such as Gecode
# unloads a blackbox library with dlclose once the search ends. On Linux,
# that also unmaps libhighs, whose code still runs at exit, and the solver
# crashes with SIGSEGV after it has printed its answer. macOS does not unmap
# it, so the crash shows only on Linux.
if(UNIX AND NOT APPLE)
  target_link_options(lp_relax PRIVATE "LINKER:-z,nodelete")
endif()
install(TARGETS lp_relax LIBRARY DESTINATION lib RUNTIME DESTINATION bin)

option(LP_RELAX_TESTS "Build the unit test and its mutants" OFF)
if(LP_RELAX_TESTS)
  set(TESTS ${CMAKE_CURRENT_SOURCE_DIR}/tests)
  add_executable(test_lp_relax ${TESTS}/test_lp_relax.cpp)
  # Deliberately unsound builds that the unit test must reject.
  set(MUTANTS FLIP_SIGN OFF_BY_ONE SUBST_OFFSET FBBT_INWARD)
  set(PROGRAMS test_lp_relax)
  foreach(m ${MUTANTS})
    string(TOLOWER ${m} name)
    add_executable(mutant_${name} ${TESTS}/test_lp_relax.cpp)
    target_compile_definitions(mutant_${name} PRIVATE LPRELAX_MUTANT_${m})
    list(APPEND PROGRAMS mutant_${name})
  endforeach()
  foreach(t ${PROGRAMS})
    target_include_directories(${t} PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
    target_link_libraries(${t} PRIVATE highs::highs)
  endforeach()
endif()
