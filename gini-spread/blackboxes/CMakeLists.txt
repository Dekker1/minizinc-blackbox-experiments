# The Gini and Spread blackboxes, for the four ways the jobshop model can use them
# (see blackbox_impl.mzn in ../models):
#   gini_bb, spread_bb    bounds propagators written in MiniZinc (*_lb.mzn), run
#                         through the MiniZinc evaluator
#   gini_val, spread_val  value blackboxes written in C++
cmake_minimum_required(VERSION 3.20)
project(gini-spread-blackboxes LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(libminizinc REQUIRED CONFIG)
find_library(MINIZINC_EVAL minizinc-eval REQUIRED HINTS ${CMAKE_PREFIX_PATH} PATH_SUFFIXES lib)

foreach(name gini spread)
  # Embed the MiniZinc source of the propagator as a C++ string.
  set(model ${CMAKE_CURRENT_SOURCE_DIR}/${name}_lb.mzn)
  set(gen ${CMAKE_CURRENT_BINARY_DIR}/${name})
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${model})
  file(READ ${model} MZN_SOURCE)
  file(WRITE ${gen}/mzn_propagator_model.h
    "#define MZN_PROPAGATOR_NAME \"${name}_lb.mzn\"\n"
    "static const char* const MZN_PROPAGATOR_MODEL = R\"MZN_MODEL(${MZN_SOURCE})MZN_MODEL\";\n")

  add_library(${name}_bb SHARED mzn_bounds_propagator.cpp)
  target_include_directories(${name}_bb PRIVATE ${gen})
  target_link_libraries(${name}_bb PRIVATE ${MINIZINC_EVAL})
  target_include_directories(${name}_bb PRIVATE ${libminizinc_INCLUDE_DIRS})

  add_library(${name}_val SHARED ${name}_val.cpp)
endforeach()

install(TARGETS gini_bb spread_bb gini_val spread_val
  RUNTIME DESTINATION bin
  LIBRARY DESTINATION lib
  ARCHIVE DESTINATION lib)
