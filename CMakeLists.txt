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

# NBENCH_PERF: count hardware events with perf_event_open where the system
# has <linux/perf_event.h>; OFF (or without it) the harness counts none on
# Linux, and says so. Programs that link nbench::bench take it.
option(NBENCH_PERF "Count hardware events with perf_event_open" ON)
if(NBENCH_PERF AND CMAKE_SYSTEM_NAME STREQUAL "Linux")
  include(CheckIncludeFileCXX)
  check_include_file_cxx(linux/perf_event.h NBENCH_HAVE_PERF_EVENT_H)
endif()
if(NOT NBENCH_PERF)
  target_compile_definitions(nbench_bench INTERFACE NBENCH_NO_PERF)
  message(STATUS "nbench: perf_event_open off (NBENCH_PERF=OFF)")
elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND NOT NBENCH_HAVE_PERF_EVENT_H)
  target_compile_definitions(nbench_bench INTERFACE NBENCH_NO_PERF)
  message(STATUS "nbench: no <linux/perf_event.h>: no hardware counters")
endif()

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

  # Cases at the protocol's edges, which the Python tests run.
  add_executable(nbench_protocol tests/protocol.cpp)
  target_link_libraries(nbench_protocol PRIVATE nbench::bench)
  target_compile_options(nbench_protocol PRIVATE ${strict})
  target_link_options(nbench_protocol PRIVATE -nostdlib++)

  # A freestanding build: -ffreestanding, NBENCH_FREESTANDING, no C library
  # header, the program supplying platform.hpp's hooks. It links the C
  # library here, which its hooks call, so the test runs it. On Linux it
  # counts with perf; nbench_freestanding_hooks, without (NBENCH_NO_PERF),
  # counts what its hooks count.
  foreach(name nbench_freestanding nbench_freestanding_hooks)
    add_executable(${name} tests/freestanding.cpp)
    target_include_directories(${name} PRIVATE
      ${CMAKE_CURRENT_SOURCE_DIR}/include)
    target_compile_features(${name} PRIVATE cxx_std_17)
    target_compile_definitions(${name} PRIVATE NBENCH_FREESTANDING)
    target_compile_options(${name} PRIVATE ${strict} -ffreestanding)
    target_link_options(${name} PRIVATE -nostdlib++)
  endforeach()
  target_compile_definitions(nbench_freestanding_hooks PRIVATE NBENCH_NO_PERF)

  # A freestanding build on Linux without the C library or hooks: static,
  # its own start, the harness's system calls its own (x86_64 and aarch64,
  # which tests/freestanding_linux.cpp starts on).
  if(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND CMAKE_SIZEOF_VOID_P EQUAL 8 AND
      CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64|amd64|aarch64|arm64)$")
    add_executable(nbench_freestanding_linux tests/freestanding_linux.cpp)
    target_include_directories(nbench_freestanding_linux PRIVATE
      ${CMAKE_CURRENT_SOURCE_DIR}/include)
    target_compile_features(nbench_freestanding_linux PRIVATE cxx_std_17)
    target_compile_definitions(nbench_freestanding_linux PRIVATE
      NBENCH_FREESTANDING)
    target_compile_options(nbench_freestanding_linux PRIVATE ${strict}
      -ffreestanding -fno-stack-protector)
    target_link_options(nbench_freestanding_linux PRIVATE -nostdlib -static)
    set(freestanding_linux ON)
  endif()

  # The example without perf_event_open (NBENCH_NO_PERF, as NBENCH_PERF=OFF
  # builds it): its counters are said uncounted, by this build.
  add_executable(nbench_no_perf examples/minimal/bench.cpp)
  target_link_libraries(nbench_no_perf PRIVATE nbench::bench)
  target_compile_definitions(nbench_no_perf PRIVATE NBENCH_NO_PERF)
  target_compile_options(nbench_no_perf PRIVATE ${strict})
  target_link_options(nbench_no_perf PRIVATE -nostdlib++)

  add_executable(nbench_empty tests/empty.cpp)
  target_link_options(nbench_empty PRIVATE -nostdlib++)
  target_link_libraries(nbench_empty PRIVATE Threads::Threads)
  add_library(nbench_alloc_count SHARED tests/alloc_count.c)

  add_test(NAME harness COMMAND Python3::Interpreter
    ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness_check.py
    $<TARGET_FILE:nbench_example> $<TARGET_FILE:nbench_empty>
    $<TARGET_FILE:nbench_alloc_count> sum/4096)
  # --counter, of the program of tests/protocol.cpp
  add_test(NAME harness_counters COMMAND Python3::Interpreter
    ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness_check.py --counters
    $<TARGET_FILE:nbench_protocol>)
  add_test(NAME harness_no_perf COMMAND nbench_no_perf --run sum/64
    --iterations 1000 --counter instructions --counter raw=0:1)
  set_tests_properties(harness_no_perf PROPERTIES
    PASS_REGULAR_EXPRESSION "\"uncounted\":{\"instructions\":\"this build has no counter for it\",\"raw\":\"this build has no counter for it\"}"
    FAIL_REGULAR_EXPRESSION "\"error\"")
  add_test(NAME freestanding COMMAND nbench_freestanding --json
    --min-time-ns 1000000)
  set_tests_properties(freestanding PROPERTIES
    PASS_REGULAR_EXPRESSION "\"case\":\"hash\".*\"cycles\".*\"case\":\"latency/step\""
    FAIL_REGULAR_EXPRESSION "\"error\"")
  # its hook nbench_cycles counts cycles; there is no nbench_instret
  add_test(NAME freestanding_hooks COMMAND nbench_freestanding_hooks --json
    --min-time-ns 1000000)
  set_tests_properties(freestanding_hooks PROPERTIES
    PASS_REGULAR_EXPRESSION "\"case\":\"hash\".*\"per_op\":{\"cycles\":[0-9]+.*\"uncounted\":{\"instructions\":\"this build has no counter for it\""
    FAIL_REGULAR_EXPRESSION "\"error\"")
  if(freestanding_linux)
    # no undefined symbol but the hooks, --list and --run, perf's counters
    # or why not, faults, memory, --cpus; then --counter, as harness_counters
    add_test(NAME freestanding_linux COMMAND Python3::Interpreter
      ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness_check.py --freestanding
      $<TARGET_FILE:nbench_freestanding_linux>)
    add_test(NAME freestanding_linux_counters COMMAND Python3::Interpreter
      ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness_check.py --counters
      $<TARGET_FILE:nbench_freestanding_linux>)
  endif()
  # The Windows programs, when MinGW-w64's compiler is here: built by it
  # directly, in windows/ (windows/nbench_example.exe ...), with the same
  # flags and warnings, without the C++ library, its runtime linked in, and address
  # randomization off, as setarch -R gives on Linux. The example is also
  # compiled with <windows.h> before the harness (protocol.cpp includes it
  # after). harness_windows checks them, and runs them where this host runs
  # Windows programs (WSL's interop, Wine); the python test runs the
  # Windows build too.
  find_program(NBENCH_MINGW_CXX x86_64-w64-mingw32-g++)
  if(NBENCH_MINGW_CXX)
    set(headers ${CMAKE_CURRENT_SOURCE_DIR}/include/nbench/bench.hpp
      ${CMAKE_CURRENT_SOURCE_DIR}/include/nbench/counters.hpp
      ${CMAKE_CURRENT_SOURCE_DIR}/include/nbench/platform.hpp)
    # the build type's flags, as the Linux programs'
    string(TOUPPER "${CMAKE_BUILD_TYPE}" type)
    separate_arguments(optimize UNIX_COMMAND
      "${CMAKE_CXX_FLAGS} ${CMAKE_CXX_FLAGS_${type}}")
    set(windows_flags -std=c++17 ${optimize} ${strict}
      -I${CMAKE_CURRENT_SOURCE_DIR}/include)
    set(windows_outputs)
    set(windows ${CMAKE_CURRENT_BINARY_DIR}/windows)
    file(MAKE_DIRECTORY ${windows})
    foreach(program example:examples/minimal/bench.cpp
        protocol:tests/protocol.cpp)
      string(REPLACE ":" ";" program ${program})
      list(GET program 0 name)
      list(GET program 1 source)
      set(object ${windows}/nbench_${name}.obj)
      set(exe ${windows}/nbench_${name}.exe)
      add_custom_command(OUTPUT ${object}
        COMMAND ${NBENCH_MINGW_CXX} ${windows_flags} -c
          ${CMAKE_CURRENT_SOURCE_DIR}/${source} -o ${object}
        DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/${source} ${headers}
        COMMENT "Compiling ${source} for Windows" VERBATIM)
      add_custom_command(OUTPUT ${exe}
        COMMAND ${NBENCH_MINGW_CXX} ${object} -o ${exe} -nostdlib++ -static
          -Wl,--disable-dynamicbase
        DEPENDS ${object} COMMENT "Linking nbench_${name}.exe" VERBATIM)
      list(APPEND windows_outputs ${object} ${exe})
    endforeach()
    set(included ${windows}/nbench_example_windows_h.obj)
    add_custom_command(OUTPUT ${included}
      COMMAND ${NBENCH_MINGW_CXX} ${windows_flags} -include windows.h -c
        ${CMAKE_CURRENT_SOURCE_DIR}/examples/minimal/bench.cpp -o ${included}
      DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/examples/minimal/bench.cpp ${headers}
      COMMENT "Compiling the example for Windows after <windows.h>" VERBATIM)
    add_custom_target(nbench_windows ALL DEPENDS ${windows_outputs} ${included})
    add_test(NAME harness_windows COMMAND Python3::Interpreter
      ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness_check.py --windows
      ${windows}/nbench_example.exe ${windows}/nbench_example.obj sum/4096)
    # 77: it cannot run a Windows program here
    set_tests_properties(harness_windows PROPERTIES SKIP_RETURN_CODE 77)
  endif()

  add_test(NAME python COMMAND Python3::Interpreter -m unittest discover -s
    ${CMAKE_CURRENT_SOURCE_DIR}/tests -p "test_*.py"
    WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR})
  set_tests_properties(python PROPERTIES ENVIRONMENT
    "NBENCH_EXAMPLE=$<TARGET_FILE:nbench_example>;NBENCH_PROTOCOL=$<TARGET_FILE:nbench_protocol>")
endif()
