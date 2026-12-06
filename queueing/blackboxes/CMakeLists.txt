# The queueing-control blackbox: bounds on the scaled expected waiting time
# and back-room staffing of a policy, and shaving of the switching points
# (see queue_bb.cpp and ../models/queue-bb.mzn).
cmake_minimum_required(VERSION 3.20)
project(queueing-blackboxes LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# No FMA contraction: the library must round exactly like the Python
# reference (queueing/evaluate.py) and the MiniZinc table, so that all three
# agree on every scaled value.
add_compile_options(-Wall -Wextra -Wpedantic -ffp-contract=off)

add_library(queue_bb SHARED queue_bb.cpp)
install(TARGETS queue_bb LIBRARY DESTINATION lib RUNTIME DESTINATION bin)
