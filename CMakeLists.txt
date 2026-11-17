cmake_minimum_required(VERSION 3.16)
project(nbench LANGUAGES CXX)

# nbench::bench: the header-only harness (include/nbench). Link it to a
# program of cases; `nbench run` runs it through a Native suite.
find_package(Threads REQUIRED)
add_library(nbench_bench INTERFACE)
add_library(nbench::bench ALIAS nbench_bench)
target_include_directories(nbench_bench INTERFACE
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
target_compile_features(nbench_bench INTERFACE cxx_std_17)
target_link_libraries(nbench_bench INTERFACE Threads::Threads)

include(GNUInstallDirs)
install(DIRECTORY include/nbench DESTINATION ${CMAKE_INSTALL_INCLUDEDIR})
install(TARGETS nbench_bench EXPORT nbench-targets)
install(EXPORT nbench-targets NAMESPACE nbench:: FILE nbench-config.cmake
  DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/nbench)

if(PROJECT_IS_TOP_LEVEL)
  option(NBENCH_BUILD_TESTS "Build the example and the harness checks" ON)
else()
  option(NBENCH_BUILD_TESTS "Build the example and the harness checks" OFF)
endif()

if(NBENCH_BUILD_TESTS)
  enable_language(C)
  enable_testing()
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  set(strict -fno-exceptions -fno-rtti -Wall -Wextra -Wpedantic -Wconversion
    -Wshadow -Werror)

  add_executable(nbench_example examples/minimal/bench.cpp)
  target_link_libraries(nbench_example PRIVATE nbench::bench)
  target_compile_options(nbench_example PRIVATE ${strict})
  # Linking without the C++ library proves the harness needs none of it.
  target_link_options(nbench_example PRIVATE -nostdlib++)

  add_executable(nbench_empty tests/empty.cpp)
  target_link_options(nbench_empty PRIVATE -nostdlib++)
  target_link_libraries(nbench_empty PRIVATE Threads::Threads)
  add_library(nbench_alloc_count SHARED tests/alloc_count.c)

  add_test(NAME harness COMMAND Python3::Interpreter
    ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness_check.py
    $<TARGET_FILE:nbench_example> $<TARGET_FILE:nbench_empty>
    $<TARGET_FILE:nbench_alloc_count> sum/4096)
  add_test(NAME python COMMAND Python3::Interpreter -m unittest discover -s
    ${CMAKE_CURRENT_SOURCE_DIR}/tests -p "test_*.py"
    WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR})
  set_tests_properties(python PROPERTIES ENVIRONMENT
    "NBENCH_EXAMPLE=$<TARGET_FILE:nbench_example>")
endif()
