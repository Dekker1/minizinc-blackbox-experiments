# The packing blackbox: placement-order propagators and wasted-space bounds
# in one library, selected by its first argument (see packing_bb.cpp,
# ../models/packing-order-bb.mzn and ../models/packing-waste-bb.mzn).
# With PACKING_TESTS=ON it also builds, without installing it, the
# brute-force unit test that tests/test_packing.py runs.
cmake_minimum_required(VERSION 3.20)
project(packing-blackboxes LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
option(PACKING_TESTS "Build the unit test" OFF)

add_compile_options(-Wall -Wextra -Wpedantic)

add_library(packing_bb SHARED packing_bb.cpp)
install(TARGETS packing_bb LIBRARY DESTINATION lib RUNTIME DESTINATION bin)

if(PACKING_TESTS)
  add_executable(test_packing_core ${CMAKE_CURRENT_SOURCE_DIR}/../tests/test_core.cpp packing_bb.cpp)
endif()
