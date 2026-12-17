# A project that uses nbench as its benchmark harness only
# (tests/cpp/consumer.cmake builds it): by add_subdirectory, or FetchContent from
# this tree (CONSUMER_MODE), of the form NBENCH_HEADER_ONLY says. Its own
# program is installed; its benchmarks link nbench::nbench or nbench::main
# where CONSUMER_BENCH.
cmake_minimum_required(VERSION 3.16)
project(consumer LANGUAGES CXX)

option(CONSUMER_BENCH "The consumer's benchmarks" ON)
set(CONSUMER_MODE subdirectory CACHE STRING "subdirectory or fetchcontent")
set(NBENCH_SOURCE "" CACHE PATH "nbench's tree")

if(CONSUMER_MODE STREQUAL "fetchcontent")
  include(FetchContent)
  FetchContent_Declare(nbench SOURCE_DIR ${NBENCH_SOURCE})
  FetchContent_MakeAvailable(nbench)
else()
  add_subdirectory(${NBENCH_SOURCE} nbench)
endif()

add_executable(consumer_app app.cpp)
install(TARGETS consumer_app RUNTIME DESTINATION bin)

if(CONSUMER_BENCH)
  enable_testing()
  add_executable(consumer_bench bench.cpp)
  target_link_libraries(consumer_bench PRIVATE nbench::nbench)
  add_executable(consumer_main main.cpp)
  target_link_libraries(consumer_main PRIVATE nbench::main)
  add_test(NAME consumer_bench COMMAND consumer_bench --run hash
    --iterations 1000)
  add_test(NAME consumer_main COMMAND consumer_main --run hash
    --iterations 1000)
endif()
