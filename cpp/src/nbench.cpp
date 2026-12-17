//
// This file is part of nbench project <https://github.com/romanpauk/nbench>
//
// See LICENSE for license and copyright information
// SPDX-License-Identifier: MIT
//

// The harness as a library, static or shared (nbench::nbench of
// NBENCH_HEADER_ONLY=OFF): what the headers declare and do not define,
// compiled once. The programs that link it are compiled with NBENCH_LINKED,
// as this is, and with its other definitions (NBENCH_SHARED,
// NBENCH_FREESTANDING, NBENCH_NO_PERF), which nbench::nbench gives them.
#define NBENCH_BUILDING 1

#if !defined(NBENCH_LINKED)
#error "the library is compiled with NBENCH_LINKED"
#endif

#include <nbench/bench.hpp>

#include <nbench/detail/bench_impl.hpp>
#include <nbench/detail/counters_impl.hpp>
#include <nbench/detail/platform_impl.hpp>
