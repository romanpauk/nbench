cmake_minimum_required(VERSION 3.16)
project(nbench VERSION 0.1.0 LANGUAGES CXX)

# The harness (cpp/include/nbench), linked to a program of cases; `nbench run`
# runs it through a Native suite. nbench::nbench is it, of the form the
# options choose: header-only (NBENCH_HEADER_ONLY, the default) or a library,
# static or, with BUILD_SHARED_LIBS, shared; hosted or freestanding
# (NBENCH_FREESTANDING); counting with perf_event_open or not (NBENCH_PERF).
# It carries what a program compiled for it is compiled with (NBENCH_LINKED,
# NBENCH_SHARED, NBENCH_FREESTANDING and -ffreestanding, NBENCH_NO_PERF).
# nbench::main gives a program of cases its main.
#
# Used by another project (add_subdirectory, FetchContent) nbench is its
# harness only: it installs nothing (NBENCH_INSTALL), builds none of its own
# tests (NBENCH_BUILD_TESTS), and its libraries build only when a target
# links them. It sets no variable of the project's, nor CMAKE_* flags; its
# targets and cache entries are nbench_ and NBENCH_ names.
if(CMAKE_SOURCE_DIR STREQUAL PROJECT_SOURCE_DIR)
  set(nbench_top ON)
else()
  set(nbench_top OFF)
endif()

option(NBENCH_HEADER_ONLY "The harness header-only, not a library" ON)
if(NBENCH_HEADER_ONLY)
  set(nbench_form header)
elseif(BUILD_SHARED_LIBS)
  set(nbench_form shared)
else()
  set(nbench_form static)
endif()

# NBENCH_FREESTANDING: the harness without the C library, one thread
# (cpp/include/nbench/platform.hpp says what the program supplies then);
# header-only or a static library, as a freestanding program links no shared
# one.
option(NBENCH_FREESTANDING "The harness freestanding: no C library" OFF)
if(NBENCH_FREESTANDING AND nbench_form STREQUAL "shared")
  message(FATAL_ERROR "nbench: NBENCH_FREESTANDING is of a header-only or "
    "static harness, not a shared one: NBENCH_HEADER_ONLY=ON, or "
    "BUILD_SHARED_LIBS=OFF")
endif()

# NBENCH_PERF: count hardware events with perf_event_open where the system
# has <linux/perf_event.h>; OFF (or without it) the harness counts none on
# Linux, and says so.
option(NBENCH_PERF "Count hardware events with perf_event_open" ON)
if(NBENCH_PERF AND CMAKE_SYSTEM_NAME STREQUAL "Linux")
  include(CheckIncludeFileCXX)
  check_include_file_cxx(linux/perf_event.h NBENCH_HAVE_PERF_EVENT_H)
endif()
set(nbench_perf ON)
if(NOT NBENCH_PERF)
  set(nbench_perf OFF)
  message(STATUS "nbench: perf_event_open off (NBENCH_PERF=OFF)")
elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND NOT NBENCH_HAVE_PERF_EVENT_H)
  set(nbench_perf OFF)
  message(STATUS "nbench: no <linux/perf_event.h>: no hardware counters")
endif()

option(NBENCH_BUILD_TESTS "Build the example and the harness checks"
  ${nbench_top})
option(NBENCH_INSTALL "Install nbench and its package" ${nbench_top})

# Not in the project's `all` when it is another's, and not installed: built
# when a target links them.
set(nbench_exclude)
if(NOT nbench_top AND NOT NBENCH_INSTALL)
  set(nbench_exclude EXCLUDE_FROM_ALL)
endif()

if(NOT NBENCH_FREESTANDING)
  find_package(Threads REQUIRED)
endif()

# nbench::nbench, of the form the options choose. A library is compiled
# from cpp/src/nbench.cpp, without exceptions or RTTI, of which it has none; a
# freestanding one without the stack protector, whose __stack_chk_fail the
# program does not supply; a shared one exports what the headers declare
# NBENCH_API, and no more, and links no C++ library, which it does not call.
if(nbench_form STREQUAL "header")
  add_library(nbench_nbench INTERFACE)
  set(scope INTERFACE)
else()
  string(TOUPPER ${nbench_form} type)
  add_library(nbench_nbench ${type} ${nbench_exclude} cpp/src/nbench.cpp)
  set(scope PUBLIC)
  set_target_properties(nbench_nbench PROPERTIES OUTPUT_NAME nbench)
  target_compile_definitions(nbench_nbench PUBLIC NBENCH_LINKED)
  target_compile_options(nbench_nbench PRIVATE -fno-exceptions -fno-rtti)
endif()
set_target_properties(nbench_nbench PROPERTIES EXPORT_NAME nbench)
if(NBENCH_INSTALL)
  include(GNUInstallDirs)
  target_include_directories(nbench_nbench ${scope}
    $<BUILD_INTERFACE:${PROJECT_SOURCE_DIR}/cpp/include>
    $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>)
else()
  target_include_directories(nbench_nbench ${scope}
    $<BUILD_INTERFACE:${PROJECT_SOURCE_DIR}/cpp/include>)
endif()
target_compile_features(nbench_nbench ${scope} cxx_std_17)
if(nbench_form STREQUAL "shared")
  target_compile_definitions(nbench_nbench PUBLIC NBENCH_SHARED)
  set_target_properties(nbench_nbench PROPERTIES CXX_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN ON)
  include(CheckCXXSourceCompiles)
  set(nbench_required ${CMAKE_REQUIRED_LINK_OPTIONS})
  set(CMAKE_REQUIRED_LINK_OPTIONS -nostdlib++)
  check_cxx_source_compiles("int main() { return 0; }" NBENCH_HAVE_NOSTDLIBXX)
  set(CMAKE_REQUIRED_LINK_OPTIONS ${nbench_required})
  if(NBENCH_HAVE_NOSTDLIBXX)
    target_link_options(nbench_nbench PRIVATE -nostdlib++)
  endif()
endif()
if(NBENCH_FREESTANDING)
  target_compile_definitions(nbench_nbench ${scope} NBENCH_FREESTANDING)
  target_compile_options(nbench_nbench ${scope} -ffreestanding)
  if(NOT nbench_form STREQUAL "header")
    target_compile_options(nbench_nbench PRIVATE -fno-stack-protector)
  endif()
else()
  target_link_libraries(nbench_nbench ${scope} Threads::Threads)
endif()
if(NOT nbench_perf)
  target_compile_definitions(nbench_nbench ${scope} NBENCH_NO_PERF)
endif()
add_library(nbench::nbench ALIAS nbench_nbench)

# nbench::main: main (NBENCH_MAIN), for a program of cases without one.
add_library(nbench_main STATIC ${nbench_exclude} cpp/src/main.cpp)
target_link_libraries(nbench_main PUBLIC nbench_nbench)
target_compile_options(nbench_main PRIVATE -fno-exceptions -fno-rtti)
if(NBENCH_FREESTANDING)
  target_compile_options(nbench_main PRIVATE -fno-stack-protector)
endif()
set_target_properties(nbench_main PROPERTIES EXPORT_NAME main)
add_library(nbench::main ALIAS nbench_main)

# find_package(nbench): nbench::nbench of the form built, and nbench::main.
if(NBENCH_INSTALL)
  include(CMakePackageConfigHelpers)
  install(DIRECTORY cpp/include/nbench DESTINATION ${CMAKE_INSTALL_INCLUDEDIR})
  install(TARGETS nbench_nbench nbench_main EXPORT nbench-targets
    ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR}
    LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
    RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
  set(nbench_cmake ${CMAKE_INSTALL_LIBDIR}/cmake/nbench)
  install(EXPORT nbench-targets NAMESPACE nbench:: FILE nbench-targets.cmake
    DESTINATION ${nbench_cmake})
  configure_file(cmake/nbench-config.cmake.in nbench-config.cmake @ONLY)
  set(arch_independent)
  if(nbench_form STREQUAL "header")
    set(arch_independent ARCH_INDEPENDENT)
  endif()
  write_basic_package_version_file(nbench-config-version.cmake
    COMPATIBILITY SameMinorVersion ${arch_independent})
  install(FILES ${CMAKE_CURRENT_BINARY_DIR}/nbench-config.cmake
    ${CMAKE_CURRENT_BINARY_DIR}/nbench-config-version.cmake
    DESTINATION ${nbench_cmake})
endif()

if(NBENCH_BUILD_TESTS)
  enable_language(C)
  enable_testing()
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  set(strict -fno-exceptions -fno-rtti -Wall -Wextra -Wpedantic -Wconversion
    -Wshadow -Werror)

  # The tests check the form this tree builds, and no other: CI builds a
  # tree of each (.github/workflows/ci.yml). Hosted, the example and the
  # cases at the protocol's edges; freestanding, cpp/tests/freestanding*.cpp.
  if(NOT nbench_form STREQUAL "header")
    target_compile_options(nbench_nbench PRIVATE ${strict})
  endif()
  target_compile_options(nbench_main PRIVATE ${strict})
  set(library)
  if(NOT nbench_form STREQUAL "header")
    set(library $<TARGET_FILE:nbench_nbench>)
  endif()

  # The harness's C++ tested in its process (cpp/tests/unit_*.cpp), with ntest,
  # nbench's sibling: fetched here only, so that a project using nbench never
  # does (FETCHCONTENT_SOURCE_DIR_NTEST: a checkout of it instead),
  # freestanding as the harness is. Freestanding on Linux (x86_64, aarch64,
  # riscv64) only, where the tests capture what the harness writes by the
  # system calls it makes itself; linked with the C library there for its
  # start, as cpp/tests/freestanding.cpp is.
  include(FetchContent)
  set(NTEST_FREESTANDING ${NBENCH_FREESTANDING})
  FetchContent_Declare(ntest
    GIT_REPOSITORY https://github.com/romanpauk/ntest.git
    GIT_TAG 163e3da19db0bc7b77e58e9897cafa8e263220a6)
  FetchContent_MakeAvailable(ntest)
  if(NOT NBENCH_FREESTANDING OR (CMAKE_SYSTEM_NAME STREQUAL "Linux" AND
      CMAKE_SIZEOF_VOID_P EQUAL 8 AND CMAKE_SYSTEM_PROCESSOR MATCHES
      "^(x86_64|AMD64|amd64|aarch64|arm64|riscv64)$"))
    add_executable(nbench_unit cpp/tests/unit_line.cpp cpp/tests/unit_counters.cpp
      cpp/tests/unit_histogram.cpp cpp/tests/unit_platform.cpp cpp/tests/unit_detail.cpp
      cpp/tests/unit_harness.cpp)
    target_link_libraries(nbench_unit PRIVATE nbench::nbench ntest::ntest)
    target_compile_options(nbench_unit PRIVATE ${strict})
    target_link_options(nbench_unit PRIVATE -nostdlib++)
    add_test(NAME unit COMMAND nbench_unit)
  endif()

  if(NOT NBENCH_FREESTANDING)
    add_executable(nbench_empty cpp/tests/empty.cpp)
    target_link_options(nbench_empty PRIVATE -nostdlib++)
    target_link_libraries(nbench_empty PRIVATE Threads::Threads)
    add_library(nbench_alloc_count SHARED cpp/tests/alloc_count.c)

    # The example, and the cases at the protocol's edges, which the Python
    # tests run; and cases without a main, nbench::main's.
    add_executable(nbench_example examples/minimal/bench.cpp)
    add_executable(nbench_protocol cpp/tests/protocol.cpp)
    add_executable(nbench_main_cases cpp/tests/no_main.cpp)
    target_link_libraries(nbench_example PRIVATE nbench::nbench)
    target_link_libraries(nbench_protocol PRIVATE nbench::nbench)
    target_link_libraries(nbench_main_cases PRIVATE nbench::main)
    foreach(program nbench_example nbench_protocol nbench_main_cases)
      target_compile_options(${program} PRIVATE ${strict})
      # Linking without the C++ library proves the harness needs none of it.
      target_link_options(${program} PRIVATE -nostdlib++)
    endforeach()

    # the example's undefined symbols and the library's, and its allocations
    add_test(NAME harness COMMAND Python3::Interpreter
      ${CMAKE_CURRENT_SOURCE_DIR}/cpp/tests/harness_check.py
      $<TARGET_FILE:nbench_example> $<TARGET_FILE:nbench_empty>
      $<TARGET_FILE:nbench_alloc_count> sum/4096 ${library})
    # --counter, of the program of cpp/tests/protocol.cpp
    add_test(NAME harness_counters COMMAND Python3::Interpreter
      ${CMAKE_CURRENT_SOURCE_DIR}/cpp/tests/harness_check.py --counters
      $<TARGET_FILE:nbench_protocol>)
    add_test(NAME harness_main COMMAND nbench_main_cases --run hash
      --iterations 1000)
    set_tests_properties(harness_main PROPERTIES
      PASS_REGULAR_EXPRESSION "\"case\":\"hash\",\"threads\":1"
      FAIL_REGULAR_EXPRESSION "\"error\"")
    if(NOT nbench_perf)
      # without perf_event_open: its counters are said uncounted
      add_test(NAME harness_no_perf COMMAND nbench_example --run sum/64
        --iterations 1000 --counter instructions --counter raw=0:1)
      set_tests_properties(harness_no_perf PROPERTIES
        PASS_REGULAR_EXPRESSION "\"uncounted\":{\"instructions\":\"this build has no counter for it\",\"raw\":\"this build has no counter for it\"}"
        FAIL_REGULAR_EXPRESSION "\"error\"")
    endif()
    # A program compiled for another harness than the library it links
    # (here without perf, the library with) does not link: its names are in
    # another inline namespace (platform.hpp).
    if(NOT nbench_form STREQUAL "header" AND nbench_perf)
      add_executable(nbench_abi_mismatch EXCLUDE_FROM_ALL
        examples/minimal/bench.cpp)
      target_link_libraries(nbench_abi_mismatch PRIVATE nbench::nbench)
      target_compile_definitions(nbench_abi_mismatch PRIVATE NBENCH_NO_PERF)
      add_test(NAME harness_abi_tag COMMAND ${CMAKE_COMMAND} --build
        ${CMAKE_BINARY_DIR} --target nbench_abi_mismatch --config $<CONFIG>)
      set_tests_properties(harness_abi_tag PROPERTIES PASS_REGULAR_EXPRESSION
        "undefined (reference to|symbol).*nbench::v[0-9]+_linked_hosted_noperf::")
    endif()

    # Used by another project: header-only and static, by add_subdirectory
    # and FetchContent (in the header-only tree: it builds both itself).
    if(nbench_form STREQUAL "header")
      add_test(NAME consumer COMMAND ${CMAKE_COMMAND}
        -DSOURCE=${PROJECT_SOURCE_DIR} -DBINARY=${CMAKE_BINARY_DIR}/consumer
        -DGENERATOR=${CMAKE_GENERATOR} -DCXX=${CMAKE_CXX_COMPILER}
        -P ${PROJECT_SOURCE_DIR}/cpp/tests/consumer.cmake)
    endif()
  else()
    # A freestanding program with the hooks (cpp/tests/freestanding.cpp), which
    # call the C library, linked here so the test runs it: it counts with
    # perf on Linux, or, without (NBENCH_PERF=OFF), by its hook nbench_cycles
    # (there is no nbench_instret).
    add_executable(nbench_freestanding cpp/tests/freestanding.cpp)
    target_link_libraries(nbench_freestanding PRIVATE nbench::nbench)
    target_compile_options(nbench_freestanding PRIVATE ${strict})
    target_link_options(nbench_freestanding PRIVATE -nostdlib++)
    add_test(NAME freestanding COMMAND nbench_freestanding --json
      --min-time-ns 1000000)
    if(nbench_perf)
      set_tests_properties(freestanding PROPERTIES
        PASS_REGULAR_EXPRESSION "\"case\":\"hash\".*\"cycles\".*\"case\":\"latency/step\""
        FAIL_REGULAR_EXPRESSION "\"error\"")
    else()
      set_tests_properties(freestanding PROPERTIES
        PASS_REGULAR_EXPRESSION "\"case\":\"hash\".*\"per_op\":{\"cycles\":[0-9]+.*\"uncounted\":{\"instructions\":\"this build has no counter for it\""
        FAIL_REGULAR_EXPRESSION "\"error\"")
    endif()
    # --list: where each case is registered
    add_test(NAME freestanding_list COMMAND nbench_freestanding --list)
    set_tests_properties(freestanding_list PROPERTIES PASS_REGULAR_EXPRESSION
      "^{\"protocol\":4}\n{\"case\":\"hash\",\"file\":\"[^\"]*freestanding.cpp\",\"line\":51}\n{\"case\":\"latency\",\"file\":\"[^\"]*freestanding.cpp\",\"line\":64}\n$")

    # A freestanding program on Linux without the C library or hooks:
    # static, its own start, the harness's system calls its own (x86_64 and
    # aarch64, which cpp/tests/freestanding_linux.cpp starts on), with perf.
    if(nbench_perf AND CMAKE_SYSTEM_NAME STREQUAL "Linux" AND
        CMAKE_SIZEOF_VOID_P EQUAL 8 AND
        CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64|amd64|aarch64|arm64)$")
      add_executable(nbench_freestanding_linux cpp/tests/freestanding_linux.cpp)
      target_link_libraries(nbench_freestanding_linux PRIVATE nbench::nbench)
      target_compile_options(nbench_freestanding_linux PRIVATE ${strict}
        -fno-stack-protector)
      target_link_options(nbench_freestanding_linux PRIVATE -nostdlib -static)
      # no undefined symbol but the hooks, --list and --run, perf's counters
      # or why not, faults, memory, --cpus; then --counter, as
      # harness_counters
      add_test(NAME freestanding_linux COMMAND Python3::Interpreter
        ${CMAKE_CURRENT_SOURCE_DIR}/cpp/tests/harness_check.py --freestanding
        $<TARGET_FILE:nbench_freestanding_linux>)
      add_test(NAME freestanding_linux_counters COMMAND Python3::Interpreter
        ${CMAKE_CURRENT_SOURCE_DIR}/cpp/tests/harness_check.py --counters
        $<TARGET_FILE:nbench_freestanding_linux>)
    endif()
  endif()

  # The Windows programs, when MinGW-w64's compiler is here: built by it
  # directly, in windows/ (windows/nbench_example.exe ...), with the same
  # flags and warnings, without the C++ library, its runtime linked in, and address
  # randomization off, as setarch -R gives on Linux: header-only, or, of a
  # tree that builds a library, with the harness static (NBENCH_LINKED,
  # cpp/src/nbench.cpp compiled to windows/nbench.obj; a DLL would be a library
  # of nbench's beside the program). The example is also compiled with
  # <windows.h> before the harness (protocol.cpp includes it after).
  # harness_windows checks them, and runs them where this host runs
  # Windows programs (WSL's interop, Wine); the python test runs the
  # Windows build too.
  if(NOT NBENCH_FREESTANDING)
    find_program(NBENCH_MINGW_CXX x86_64-w64-mingw32-g++)
  endif()
  if(NBENCH_MINGW_CXX AND NOT NBENCH_FREESTANDING)
    file(GLOB headers ${CMAKE_CURRENT_SOURCE_DIR}/cpp/include/nbench/*.hpp
      ${CMAKE_CURRENT_SOURCE_DIR}/cpp/include/nbench/detail/*.hpp)
    # the build type's flags, as the Linux programs'
    string(TOUPPER "${CMAKE_BUILD_TYPE}" type)
    separate_arguments(optimize UNIX_COMMAND
      "${CMAKE_CXX_FLAGS} ${CMAKE_CXX_FLAGS_${type}}")
    set(windows_flags -std=c++17 ${optimize} ${strict}
      -I${CMAKE_CURRENT_SOURCE_DIR}/cpp/include)
    set(windows ${CMAKE_CURRENT_BINARY_DIR}/windows)
    set(windows_library)
    if(NOT nbench_form STREQUAL "header")
      list(APPEND windows_flags -DNBENCH_LINKED)
      set(windows_library ${windows}/nbench.obj)
    endif()
    set(windows_outputs)
    file(MAKE_DIRECTORY ${windows})
    set(sources nbench_example:examples/minimal/bench.cpp
      nbench_protocol:cpp/tests/protocol.cpp)
    if(windows_library)
      list(APPEND sources nbench:cpp/src/nbench.cpp)
    endif()
    foreach(program ${sources})
      string(REPLACE ":" ";" program ${program})
      list(GET program 0 name)
      list(GET program 1 source)
      set(object ${windows}/${name}.obj)
      add_custom_command(OUTPUT ${object}
        COMMAND ${NBENCH_MINGW_CXX} ${windows_flags} -c
          ${CMAKE_CURRENT_SOURCE_DIR}/${source} -o ${object}
        DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/${source} ${headers}
        COMMENT "Compiling ${source} for Windows" VERBATIM)
      list(APPEND windows_outputs ${object})
    endforeach()
    foreach(name nbench_example nbench_protocol)
      set(exe ${windows}/${name}.exe)
      add_custom_command(OUTPUT ${exe}
        COMMAND ${NBENCH_MINGW_CXX} ${windows}/${name}.obj ${windows_library}
          -o ${exe} -nostdlib++ -static -Wl,--disable-dynamicbase
        DEPENDS ${windows}/${name}.obj ${windows_library}
        COMMENT "Linking ${name}.exe" VERBATIM)
      list(APPEND windows_outputs ${exe})
    endforeach()
    set(included ${windows}/nbench_example_windows_h.obj)
    add_custom_command(OUTPUT ${included}
      COMMAND ${NBENCH_MINGW_CXX} ${windows_flags} -include windows.h -c
        ${CMAKE_CURRENT_SOURCE_DIR}/examples/minimal/bench.cpp -o ${included}
      DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/examples/minimal/bench.cpp ${headers}
      COMMENT "Compiling the example for Windows after <windows.h>" VERBATIM)
    add_custom_target(nbench_windows ALL DEPENDS ${windows_outputs} ${included})
    add_test(NAME harness_windows COMMAND Python3::Interpreter
      ${CMAKE_CURRENT_SOURCE_DIR}/cpp/tests/harness_check.py --windows
      ${windows}/nbench_example.exe ${windows}/nbench_example.obj sum/4096
      ${windows_library})
    # 77: it cannot run a Windows program here
    set_tests_properties(harness_windows PROPERTIES SKIP_RETURN_CODE 77)
  endif()

  if(NOT NBENCH_FREESTANDING)
    add_test(NAME python COMMAND Python3::Interpreter -m unittest discover
      -s ${CMAKE_CURRENT_SOURCE_DIR}/python/tests -p "test_*.py"
      WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR})
    set_tests_properties(python PROPERTIES ENVIRONMENT
      "NBENCH_EXAMPLE=$<TARGET_FILE:nbench_example>;NBENCH_PROTOCOL=$<TARGET_FILE:nbench_protocol>;PYTHONPATH=${CMAKE_CURRENT_SOURCE_DIR}/python")
  endif()

  # nbench's own overhead benchmark: cases of nothing or small work, and the
  # same loops without the harness (-DOVERHEAD_RAW), run by nbench itself.
  add_executable(nbench_overhead examples/overhead/bench.cpp)
  add_executable(nbench_overhead_raw examples/overhead/bench.cpp)
  target_compile_definitions(nbench_overhead_raw PRIVATE OVERHEAD_RAW)
  foreach(program nbench_overhead nbench_overhead_raw)
    target_link_libraries(${program} PRIVATE nbench::nbench)
    target_compile_options(${program} PRIVATE ${strict})
    target_link_options(${program} PRIVATE -nostdlib++)
  endforeach()
  if(nbench_perf)
    add_test(NAME overhead COMMAND Python3::Interpreter -m nbench run
      -C ${CMAKE_CURRENT_SOURCE_DIR}/examples/overhead/nbench_conf.py
      -v this=${CMAKE_BINARY_DIR})
    set_tests_properties(overhead PROPERTIES ENVIRONMENT
      "PYTHONPATH=${CMAKE_CURRENT_SOURCE_DIR}/python")
  endif()
endif()
