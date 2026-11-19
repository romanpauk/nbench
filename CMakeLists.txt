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

  # Cases at the protocol's edges, which the Python tests run.
  add_executable(nbench_protocol tests/protocol.cpp)
  target_link_libraries(nbench_protocol PRIVATE nbench::bench)
  target_compile_options(nbench_protocol PRIVATE ${strict})
  target_link_options(nbench_protocol PRIVATE -nostdlib++)

  # A freestanding build: -ffreestanding, NBENCH_FREESTANDING, no C library
  # header, the program supplying platform.hpp's hooks. It links the C
  # library here, which its hooks call, so the test runs it.
  add_executable(nbench_freestanding tests/freestanding.cpp)
  target_include_directories(nbench_freestanding PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/include)
  target_compile_features(nbench_freestanding PRIVATE cxx_std_17)
  target_compile_definitions(nbench_freestanding PRIVATE NBENCH_FREESTANDING)
  target_compile_options(nbench_freestanding PRIVATE ${strict} -ffreestanding)
  target_link_options(nbench_freestanding PRIVATE -nostdlib++)

  add_executable(nbench_empty tests/empty.cpp)
  target_link_options(nbench_empty PRIVATE -nostdlib++)
  target_link_libraries(nbench_empty PRIVATE Threads::Threads)
  add_library(nbench_alloc_count SHARED tests/alloc_count.c)

  add_test(NAME harness COMMAND Python3::Interpreter
    ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness_check.py
    $<TARGET_FILE:nbench_example> $<TARGET_FILE:nbench_empty>
    $<TARGET_FILE:nbench_alloc_count> sum/4096)
  add_test(NAME freestanding COMMAND nbench_freestanding --json
    --min-time-ns 1000000)
  set_tests_properties(freestanding PROPERTIES
    PASS_REGULAR_EXPRESSION "\"case\":\"hash\".*\"cycles\".*\"case\":\"latency/step\""
    FAIL_REGULAR_EXPRESSION "\"error\"")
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
