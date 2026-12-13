# The Kakuro bounds propagator, written in MiniZinc (kakuro_lb.mzn) and run
# through the MiniZinc evaluator. The C++ wrapper is the one gini-spread uses.
cmake_minimum_required(VERSION 3.20)
project(kakuro-blackboxes LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(libminizinc REQUIRED CONFIG)
find_library(MINIZINC_EVAL minizinc-eval REQUIRED HINTS ${CMAKE_PREFIX_PATH} PATH_SUFFIXES lib)

# Embed the MiniZinc source of the propagator as a C++ string.
set(model ${CMAKE_CURRENT_SOURCE_DIR}/kakuro_lb.mzn)
set(gen ${CMAKE_CURRENT_BINARY_DIR}/kakuro)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${model})
file(READ ${model} MZN_SOURCE)
file(WRITE ${gen}/mzn_propagator_model.h
  "#define MZN_PROPAGATOR_NAME \"kakuro_lb.mzn\"\n"
  "static const char* const MZN_PROPAGATOR_MODEL = R\"MZN_MODEL(${MZN_SOURCE})MZN_MODEL\";\n")

add_library(kakuro_bb SHARED
  ${CMAKE_CURRENT_SOURCE_DIR}/../../gini-spread/blackboxes/mzn_bounds_propagator.cpp)
target_include_directories(kakuro_bb PRIVATE ${gen})
target_link_libraries(kakuro_bb PRIVATE ${MINIZINC_EVAL})
target_include_directories(kakuro_bb PRIVATE ${libminizinc_INCLUDE_DIRS})

install(TARGETS kakuro_bb
  RUNTIME DESTINATION bin
  LIBRARY DESTINATION lib
  ARCHIVE DESTINATION lib)
