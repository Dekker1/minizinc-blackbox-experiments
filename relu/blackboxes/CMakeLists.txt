# The ReLU network blackbox: one propagator per control step (see
# ../models/relu-blackbox.mzn and relu-value.mzn).
#   nn_bb    interval, linear and linear-back bounds propagators, and the
#            value propagator, chosen by the first argument
# With RELU_TESTS=ON it also builds, without installing it, the unit test
# that tests/test_relu.py runs on every network.
cmake_minimum_required(VERSION 3.20)
project(relu-blackboxes LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
option(RELU_TESTS "Build the unit test" OFF)

add_compile_options(-Wall -Wextra -Wpedantic)

add_library(nn_bb SHARED nn_bb.cpp)
install(TARGETS nn_bb LIBRARY DESTINATION lib RUNTIME DESTINATION bin)

if(RELU_TESTS)
  add_executable(test_nn ${CMAKE_CURRENT_SOURCE_DIR}/../tests/test_nn.cpp)
endif()
