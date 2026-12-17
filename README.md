# nbench

nbench measures and compares workloads. You describe your benchmarks in a
Python file, `nbench_conf.py`, and nbench runs them under each build or setup
that you want to compare. nbench calls each of these a variant. It runs every
case in a fresh process on a core of its own, repeats it, keeps the best
repetition and writes a report that compares the variants.

nbench has two parts:

- The `nbench` command runs benchmarks, stores their results and writes
  reports. It needs Python 3.14 or later and uses only the standard library.
- The C++17 harness in
  [cpp/include/nbench/bench.hpp](cpp/include/nbench/bench.hpp) is a library
  for writing benchmarks. It does not allocate memory, throw exceptions or
  use RTTI. You can use it as a header-only library or build it as a static
  or shared library.

nbench can also run Google Benchmark programs, shell commands and Python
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
`sum/65536`. The `nbench_conf.py` next to it tells nbench how to build the
program and which cases to run:

```python
from nbench import Config, Native, cmake

config = Config(
    name="demo",
    build=[cmake(targets=["bench"])],
    suites=[Native("work", "{build}/bench")],
)
```

`Native` is a suite that runs every case of a program built with the harness.
`cmake` is the build step that nbench uses when a variant names a commit or
CMake options instead of an existing build.

Suppose you add a second multiplication to `mix()` and want to know what it
costs. This command builds the committed code as the variant `base` and the
working tree as the variant `new`, and runs every case under both:

```
$ nbench run -v base=git:main -v new=cmake:
preparing base
preparing new
4 cases in 1 suites, 2 variants: 16 runs side by side -> build/nbench/reports/2026-12-17-222855-c786cd0
build/nbench/reports/2026-12-17-222855-c786cd0/report.md
build/nbench/reports/2026-12-17-222855-c786cd0/report.html
build/nbench/reports/explorer.html
```

nbench prints absolute paths. They are shortened here. The report in
`report.md` has a table for each group of metrics. This is part of it:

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

`base` is the reference, the variant that the others are compared to. Its
column shows absolute values. The other columns show ratios to the
reference, so `new` takes 1.72 times as long per call and runs 1.29 times as
many instructions. nbench ranks the variants by one primary metric, here the
time per operation. In its table, the best value in each row is bold.

## Getting started

Install nbench with pip, or add it to a uv project:

```sh
pip install git+https://github.com/romanpauk/nbench
uv add --dev git+https://github.com/romanpauk/nbench
```

Add the harness to your CMake project and link your benchmark program
against `nbench::nbench`:

```cmake
include(FetchContent)
FetchContent_Declare(nbench
  GIT_REPOSITORY https://github.com/romanpauk/nbench.git
  GIT_TAG master)
FetchContent_MakeAvailable(nbench)

add_executable(bench bench.cpp)
target_link_libraries(bench PRIVATE nbench::nbench)
```

Write `nbench_conf.py` in the root of your repository, or as
`benchmarks/nbench_conf.py`. nbench looks for it in the current directory and
its parents, up to the root of the Git repository. Then build the program and
run it as a single variant, or compare variants:

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build
nbench run -v main=build                     # one variant: the build in build/
nbench run -v base=git:main -v new=cmake:    # the last commit against the working tree
```

Each run writes its reports to a new directory under `build/nbench/reports/`
in the repository. `build/nbench/reports/latest` links to the latest complete
run, and `build/nbench/reports/explorer.html` shows every run on one page.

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
