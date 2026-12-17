# nbench used by another project (cpp/tests/consumer), a ctest test by cmake -P:
# by add_subdirectory and by FetchContent, header-only and static, it
# installs nothing of nbench, registers none of nbench's tests, builds
# nothing of nbench that no target of the project links, fetches nothing
# (ntest is of nbench's tests), and the project's benchmarks, of
# nbench::nbench and nbench::main, build and run.
#
#   cmake -DSOURCE=<nbench> -DBINARY=<dir> -DGENERATOR=<g> -DCXX=<compiler>
#         -P consumer.cmake
set(failures)
function(step)
  execute_process(COMMAND ${ARGN} RESULT_VARIABLE status OUTPUT_VARIABLE out
    ERROR_VARIABLE out)
  if(NOT status EQUAL 0)
    message(FATAL_ERROR "${ARGN}: ${status}\n${out}")
  endif()
  set(out "${out}" PARENT_SCOPE)
endfunction()
foreach(mode subdirectory fetchcontent)
  foreach(form header static)
    set(dir ${BINARY}/${mode}-${form})
    file(REMOVE_RECURSE ${dir})
    set(header_only ON)
    if(form STREQUAL "static")
      set(header_only OFF)
    endif()
    set(configure ${CMAKE_COMMAND} -S ${SOURCE}/cpp/tests/consumer -B ${dir}
      -G ${GENERATOR} -DCMAKE_CXX_COMPILER=${CXX} -DCMAKE_BUILD_TYPE=Release
      -DNBENCH_SOURCE=${SOURCE} -DCONSUMER_MODE=${mode}
      -DNBENCH_HEADER_ONLY=${header_only})
    # without benchmarks: nothing of nbench built, no target of its tests
    step(${configure} -DCONSUMER_BENCH=OFF)
    if(out MATCHES "[Nn][Tt][Ee][Ss][Tt]")
      list(APPEND failures "${mode} ${form}: ntest fetched")
    endif()
    step(${CMAKE_COMMAND} --build ${dir})
    file(GLOB_RECURSE built ${dir}/*nbench*.a ${dir}/*nbench*.so
      ${dir}/*nbench*.o ${dir}/*nbench*.obj)
    if(built)
      list(APPEND failures "${mode} ${form}: built ${built}")
    endif()
    step(${CMAKE_COMMAND} --build ${dir} --target help)
    if(out MATCHES "nbench_(example|protocol|main_cases|unit|empty|alloc_count|freestanding|windows|abi)")
      list(APPEND failures "${mode} ${form}: a target of nbench's tests")
    endif()
    # with them: they build and run, and the install has none of nbench
    step(${configure} -DCONSUMER_BENCH=ON)
    if(out MATCHES "[Nn][Tt][Ee][Ss][Tt]")
      list(APPEND failures "${mode} ${form}: ntest fetched")
    endif()
    step(${CMAKE_COMMAND} --build ${dir})
    file(GLOB_RECURSE built ${dir}/*nbench*.a ${dir}/*nbench*.so)
    if(form STREQUAL "static" AND NOT built)
      list(APPEND failures "${mode} ${form}: the library not built")
    endif()
    step(${dir}/consumer_bench --run hash --iterations 1000)
    if(NOT out MATCHES "\"case\":\"hash\"")
      list(APPEND failures "${mode} ${form}: the benchmark: ${out}")
    endif()
    step(${dir}/consumer_main --run hash --iterations 1000)
    if(NOT out MATCHES "\"case\":\"hash\"")
      list(APPEND failures "${mode} ${form}: the main: ${out}")
    endif()
    # only the project's tests are registered
    step(${CMAKE_CTEST_COMMAND} --test-dir ${dir} -N)
    if(NOT out MATCHES "Total Tests: 2")
      list(APPEND failures "${mode} ${form}: ctest: ${out}")
    endif()
    step(${CMAKE_CTEST_COMMAND} --test-dir ${dir} --output-on-failure)
    step(${CMAKE_COMMAND} --install ${dir} --prefix ${dir}/prefix)
    file(GLOB_RECURSE installed RELATIVE ${dir}/prefix ${dir}/prefix/*)
    if(NOT installed MATCHES "^bin/consumer_app(\\.exe)?$")
      list(APPEND failures "${mode} ${form}: installed ${installed}")
    endif()
    message("${mode} ${form}: checked")
  endforeach()
endforeach()
if(failures)
  string(REPLACE ";" "\n  " failures "${failures}")
  message(FATAL_ERROR "consumer.cmake:\n  ${failures}")
endif()
