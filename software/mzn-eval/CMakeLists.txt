cmake_minimum_required(VERSION 3.20)
project(mzn-eval LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(libminizinc REQUIRED CONFIG)

add_library(minizinc-eval SHARED lib/minizinc_eval.cpp)
target_include_directories(minizinc-eval PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
target_include_directories(minizinc-eval PRIVATE ${libminizinc_INCLUDE_DIRS})
target_link_libraries(minizinc-eval PRIVATE mzn)

add_executable(test_mzn_eval test/test_mzn_eval.cpp)
target_link_libraries(test_mzn_eval PRIVATE minizinc-eval)
enable_testing()
add_test(NAME test_mzn_eval COMMAND test_mzn_eval)

install(TARGETS minizinc-eval test_mzn_eval
  RUNTIME DESTINATION bin
  LIBRARY DESTINATION lib
  ARCHIVE DESTINATION lib)
install(FILES include/minizinc/minizinc_eval.hh DESTINATION include/minizinc)
