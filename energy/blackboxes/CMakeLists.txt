# The energetic-reasoning blackbox: one bounds propagator per cumulative
# resource whose tasks have a fixed energy (see ../models/energy-bb.mzn and
# sched-energy-bb.mzn).
# With ENERGY_TESTS=ON it also builds, without installing it, the brute-force
# unit test that tests/test_energy.py runs.
cmake_minimum_required(VERSION 3.20)
project(energy-blackboxes LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
option(ENERGY_TESTS "Build the unit test" OFF)

add_compile_options(-Wall -Wextra -Wpedantic)

add_library(energy_bb SHARED energy_bb.cpp)
install(TARGETS energy_bb LIBRARY DESTINATION lib RUNTIME DESTINATION bin)

if(ENERGY_TESTS)
  add_executable(test_energy_bb ${CMAKE_CURRENT_SOURCE_DIR}/../tests/test_energy_bb.cpp)
endif()
