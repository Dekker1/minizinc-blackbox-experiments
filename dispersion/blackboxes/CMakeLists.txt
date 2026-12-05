# The p-dispersion blackbox: forward checking for the minimum distance over
# all positions, or over one pair of positions (see pdisp_bb.cpp,
# ../models/pdisp-bb.mzn and ../models/pdisp-bbpair.mzn).
cmake_minimum_required(VERSION 3.20)
project(dispersion-blackboxes LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_compile_options(-Wall -Wextra -Wpedantic)

add_library(pdisp_bb SHARED pdisp_bb.cpp)
install(TARGETS pdisp_bb LIBRARY DESTINATION lib RUNTIME DESTINATION bin)
