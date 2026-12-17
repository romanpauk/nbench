# nbench

nbench measures and compares workloads. A project defines its benchmark
suites and the variants to compare in `nbench_conf.py`. A variant is a build
or execution setup: a Git commit, a set of CMake options, a library loaded
through `LD_PRELOAD`, a compiler or a runner. nbench runs every case in a
separate process pinned to dedicated cores, repeats it, keeps the best
repetition and writes a report that compares the variants.

nbench consists of two parts:

- The `nbench` command runs benchmarks, stores their results and generates
  reports. It requires Python 3.14 or later and depends only on the standard
  library.
- The C++17 harness in
  [cpp/include/nbench/bench.hpp](cpp/include/nbench/bench.hpp) is a library
  for writing benchmarks. It does not allocate memory and uses neither
  exceptions nor RTTI. It can be used header-only or built as a static or
  shared library.

nbench also runs Google Benchmark programs, shell commands and Python
functions.

## Example

A shortened version of [examples/minimal/bench.cpp](examples/minimal/bench.cpp):

```cpp
#include <nbench/bench.hpp>

#include <stdint.h>

static uint64_t mix(uint64_t x) {
  x ^= x >> 33;
  x *= 0xff51afd7ed558ccdull;
  x ^= x >> 33;
  return x;
}

// One operation is one call of mix().
static void hash(nbench::State &s) {
  uint64_t x = 1;
  for ([[maybe_unused]] auto _ : s) {
    x = mix(x);
    nbench::keep(x);
  }
}
NBENCH(hash, "hash");

// Sums `size` words. One operation is one word.
static void sum(nbench::State &s) {
  static uint64_t words[1 << 16];
  const uint64_t size = s.arg(0);
  for (uint64_t i = 0; i < size; ++i) words[i] = i;
  uint64_t total = 0;
  for ([[maybe_unused]] auto _ : s) {
    for (uint64_t i = 0; i < size; ++i) total += words[i];
    nbench::keep(total);
  }
  s.operations(size);
}
NBENCH(sum, "sum", nbench::args{{64}, {4096}, {65536}});

NBENCH_MAIN();
```

The program registers four cases: `hash`, `sum/64`, `sum/4096` and
`sum/65536`. The accompanying `nbench_conf.py` defines how the program is
built and which cases run:

```python
from nbench import Config, Native, cmake

config = Config(
    name="demo",
    build=[cmake(targets=["bench"])],
    suites=[Native("work", "{build}/bench")],
)
```

A `Native` suite runs every case of a program built with the harness.
`cmake` is the build step that nbench applies when a variant names a commit
or CMake options instead of an existing build directory.

In the following example, the working tree adds a second multiplication to
`mix()`. The command builds the committed code as variant `base` and the
working tree as variant `new`, and runs every case under both:

```
$ nbench run -v base=git:main -v new=cmake:
preparing base
preparing new
4 cases in 1 suites, 2 variants: 16 runs side by side -> build/nbench/reports/2026-12-17-222855-c786cd0
build/nbench/reports/2026-12-17-222855-c786cd0/report.md
build/nbench/reports/2026-12-17-222855-c786cd0/report.html
build/nbench/reports/explorer.html
```

nbench prints absolute paths; they are shortened here. `report.md`
contains one table per group of metrics. An excerpt:

```
### hash

Time (ns/op):

| case | base | new |
|---|---:|---:|
| `hash` | **1.30** | 1.72 |

Cycles (/op) / Instructions (/op):

| case | base | new |
|---|---:|---:|
| `hash` | 7.00 / 14.0 | 1.71 / 1.29 |
```

`base` is the reference, the variant against which the others are
compared. Its column contains absolute values and the other columns contain
ratios to the reference: `new` takes 1.72 times as long per call and executes
1.29 times as many instructions. Variants are ranked by a single primary
metric, here the time per operation. In the primary metric's table, the best
value in each row is set in bold.

## Getting started

Install nbench with pip or add it to a uv project:

```sh
pip install git+https://github.com/romanpauk/nbench
uv add --dev git+https://github.com/romanpauk/nbench
```

Add the harness to the CMake project and link the benchmark program against
`nbench::nbench`:

```cmake
include(FetchContent)
FetchContent_Declare(nbench
  GIT_REPOSITORY https://github.com/romanpauk/nbench.git
  GIT_TAG master)
FetchContent_MakeAvailable(nbench)

add_executable(bench bench.cpp)
target_link_libraries(bench PRIVATE nbench::nbench)
```

Place `nbench_conf.py` in the repository root or at
`benchmarks/nbench_conf.py`. nbench searches the current directory and its
parents up to the root of the Git repository. Build the program, then run it
as a single variant or compare variants:

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build
nbench run -v main=build                     # one variant: the build in build/
nbench run -v base=git:main -v new=cmake:    # the last commit against the working tree
```

Each run writes its reports to a new directory under `build/nbench/reports/`
in the repository. `build/nbench/reports/latest` points to the latest
complete run, and `build/nbench/reports/explorer.html` shows all runs on a
single page.

## Documentation

- [Writing benchmarks](docs/writing-benchmarks.md): the C++ harness and its
  API.
- [Configuration](docs/configuration.md): `nbench_conf.py`, variants, suites,
  counters and metrics.
- [Running benchmarks](docs/running.md): the commands, how cases run, run
  limits and the run directory.
- [Comparing variants and runs](docs/comparing.md): references, baselines,
  `nbench ab`, `nbench diff` and regression gates.
- [Queries and agents](docs/querying.md): `nbench query` and `nbench mcp`.
- [The explorer](docs/explorer.md): the HTML page with every run.
- [Running in CI](docs/ci.md): run histories and the GitHub Actions workflow.
- [Building the harness](docs/building.md): CMake options, library forms and
  platforms.
- [Developing nbench](docs/development.md): nbench's own tests and tools.
- [Internals](docs/internals.md): the package layout and the result format.

## License

MIT. See [LICENSE](LICENSE).
