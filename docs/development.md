# Developing nbench

This page describes how to build and test nbench itself, the tools used to
develop it, its overhead benchmark, its CI and the source of the explorer
page.

## Building and running the tests

Build the harness and run all tests with CMake and CTest:

```sh
cmake -S . -B build/header -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/header
ctest --test-dir build/header
```

To run only the Python tests:

```sh
PYTHONPATH=python python3 -m unittest discover -s python/tests
```

The tests that need a harness program run only when `NBENCH_EXAMPLE` names
the example program of a build tree, such as
`build/header/nbench_example`. Otherwise they are skipped. The `python` test
in CTest sets it to the example of its own tree.

A build tree tests only the form selected by its options. To test another
form, configure a separate tree, for example with `-DNBENCH_HEADER_ONLY=OFF`,
`-DNBENCH_FREESTANDING=ON` or `-DNBENCH_PERF=OFF`. [Building
nbench](building.md) describes the options.

The tests fetch [ntest](https://github.com/romanpauk/ntest), nbench's sibling
project, at a pinned commit. To use a local checkout of ntest instead, pass
`-DFETCHCONTENT_SOURCE_DIR_NTEST=PATH`.

## Continuous integration

CI is defined in [.github/workflows/ci.yml](../.github/workflows/ci.yml). It
runs on pushes to `master`, on pull requests, once a day and on demand. All
builds are Release builds. It has these jobs:

- `python` runs ruff and mypy, builds the header-only tree, runs the
  `harness` tests and then the Python tests with coverage.
- `linux` and `linux-arm64` build the harness on Ubuntu 26.04 on x86_64 and
  arm64, with GCC 14 and 15 and Clang 20 and 22. Each compiler builds six
  forms: header-only, static, shared, freestanding static, freestanding
  without perf and hosted without perf. Each runs all CTest tests except `python`.
- `mingw-cross` builds a header-only tree with GCC 15 and the MinGW-w64
  cross-compiler and runs the `harness_windows` test.
- `explorer` type-checks and tests the explorer source. It also checks that
  the committed page matches the source and runs the browser tests.

When a job fails, it uploads the CMake logs and the test output as an
artifact. The `explorer` job also uploads the screenshots and results of the
browser tests.

## The tests

### Unit tests

`unit` tests the harness in its own process with ntest. The tests are in
`cpp/tests/unit_*.cpp`:

- [unit_line.cpp](../cpp/tests/unit_line.cpp) tests how `Line` encodes JSON,
  including escapes, integers, floating-point numbers, nesting and lines
  longer than its buffer. It also tests what `Context` writes.
- [unit_counters.cpp](../cpp/tests/unit_counters.cpp) tests the counter
  names and the `--counter` specifications. It also tests why a
  specification is refused and why a counter is not counted.
- [unit_histogram.cpp](../cpp/tests/unit_histogram.cpp) tests the buckets
  and quantiles of `Histogram` and the values it reports.
- [unit_platform.cpp](../cpp/tests/unit_platform.cpp) tests the text helpers,
  CPU lists, the clocks, case options and `Policy`, which decides when a case
  has run enough.
- [unit_harness.cpp](../cpp/tests/unit_harness.cpp) tests how cases are
  registered and named, and the state of a run: fixed and calibrated loops,
  leaving the loop early, pausing, operations, counts, values and failures.
  It also runs `nbench::main` on its own cases and captures the output of
  `--list`, `--run`, `--filter`, tables, repetitions, threads, reserved keys,
  `--counter` and usage errors.
- [unit_detail.cpp](../cpp/tests/unit_detail.cpp) runs only in header-only
  trees. It tests the table text and the reserved keys, which only a
  header-only build can see.

In freestanding trees, `unit` runs only on Linux on x86_64, aarch64 and
riscv64, where the tests capture the output that the harness writes through
its own system calls.

### The harness and its example

These tests run in hosted trees:

- `harness` builds the example with `-fno-exceptions -fno-rtti -nostdlib++`
  and strict warnings. It checks that the example and the library refer to
  no allocation functions, exception handling, RTTI or C++ library code, and
  that a shared library does not depend on the C++ library. It also checks
  that `--list` and a single-threaded `--run` allocate no more than an empty
  program, using the allocation counter in
  [cpp/tests/alloc_count.c](../cpp/tests/alloc_count.c).
- `harness_counters` checks `--counter` with the program of
  [cpp/tests/protocol.cpp](../cpp/tests/protocol.cpp): the default counters,
  a subset by name, a raw event, a name given twice and the specifications
  that the program refuses.
- `harness_main` runs a program that gets its `main` from `nbench::main`.
- `harness_no_perf` runs in trees built with `NBENCH_PERF=OFF`. It checks
  that the counters are reported as uncounted with the right reason.

[cpp/tests/harness_check.py](../cpp/tests/harness_check.py) implements the
`harness` and `harness_counters` checks.

### Library forms and use from other projects

`harness_abi_tag` runs in trees that build a static or shared library with
perf. It checks that a program compiled without perf fails to link against
the library.

`consumer` runs in the header-only tree. It uses
[cpp/tests/consumer.cmake](../cpp/tests/consumer.cmake) to build the small
project in [cpp/tests/consumer](../cpp/tests/consumer), which adds nbench
with `add_subdirectory` and with `FetchContent`, in the header-only and the
static form. It checks that nbench installs nothing, fetches nothing, adds
none of its own test targets and builds only what the project links.

### Freestanding

`freestanding` builds [cpp/tests/freestanding.cpp](../cpp/tests/freestanding.cpp),
which provides the hooks, and runs it. With perf, it counts through
`perf_event_open`. Without perf, it counts cycles through its
`nbench_cycles` hook.

On Linux on x86_64 and aarch64 with perf, freestanding trees also build
[cpp/tests/freestanding_linux.cpp](../cpp/tests/freestanding_linux.cpp),
which uses neither the C library nor the hooks. `freestanding_linux` checks
that it leaves nothing undefined except the optional hooks, and that it
reports counters, faults and memory and accepts `--cpus`.
`freestanding_linux_counters` checks `--counter` as `harness_counters` does.

### Windows

When `x86_64-w64-mingw32-g++` is found, hosted trees also cross-compile the
example and `cpp/tests/protocol.cpp` for Windows into `windows/` in the
build tree. In a tree that builds a library, the harness is linked
statically. The example is also compiled after `<windows.h>`, to check that
the harness's Win32 declarations agree with it.

`harness_windows` checks the symbols of these programs and that they import
only DLLs that come with Windows. If the host can run Windows programs,
through WSL interop or Wine, it also runs them. Otherwise the test is
reported as skipped. The Python tests also run the Windows programs when the
host can run them.

### Python tests

`python` runs the Python tests in [python/tests](../python/tests) with the
example and the protocol program of the build tree:

- `test_parsing.py` tests variants, the parsers of every suite, aggregated
  repetitions and derived values.
- `test_config.py` tests configs, Git variants, collectors, parsers and
  derivations.
- `test_counters.py` tests how counters are chosen and resolved to perf
  events, and their metrics.
- `test_limits.py` tests run limits, budgets, repetitions in one process and
  calibration in the harness.
- `test_iterations.py` tests iteration reuse, selections, baselines, what is
  not compared and the output of gates.
- `test_guard.py` tests timeouts and memory limits.
- `test_analysis.py` tests gaps, changes and explanations, and checks that
  the explorer's test vectors are up to date.
- `test_store.py` tests result versions, the stored form, histories and
  archives.
- `test_synthetic.py` checks that the synthetic explorer fixture matches what
  [python/tests/synthetic.py](../python/tests/synthetic.py) generates.
- `test_end_to_end.py` runs `nbench run`, `report`, `diff`, `import`,
  `query`, `mcp` and background jobs on a small project.

## Development tools

The development tools are pinned in the `dev` group of
[pyproject.toml](../pyproject.toml). nbench itself needs only the Python
standard library.

```sh
uv sync --group dev
uv run ruff check python cpp/tests       # lint
uv run ruff format python cpp/tests      # format
uv run mypy                              # type-check
uv run coverage run -m unittest discover -s python/tests
uv run coverage combine
uv run coverage report                   # fails below 80% branch coverage
uv run pre-commit install                # run the checks before each commit
```

mypy checks the package, the tests and `cpp/tests/harness_check.py`. The
core modules that every reader of results goes through, such as `store`,
`model`, `analysis` and `query`, must be fully typed. Coverage includes the
nbench processes that the tests start.

## The overhead benchmark

[examples/overhead/bench.cpp](../examples/overhead/bench.cpp) measures the
cost of the harness, and nbench runs it. The file is built twice. As
`nbench_overhead`, it is an nbench program with three cases:

- `overhead/empty` has an empty loop.
- `overhead/hash` runs one mix of a hash function per iteration.
- `overhead/batch` runs 64 mixes per iteration, as 64 operations.

As `nbench_overhead_raw`, compiled with `-DOVERHEAD_RAW`, it runs the same
`hash` and `batch` loops without the harness and counts them with
`nbench::Counters`.
[examples/overhead/nbench_conf.py](../examples/overhead/nbench_conf.py) runs
both programs as two suites and reports instructions per operation. In build
trees with perf, the `overhead` test in CTest runs it and writes its reports
to `build/overhead/reports`. To run it yourself, use a Release build:

```sh
nbench run -C examples/overhead/nbench_conf.py -v this=build/header
```

The `report.md` of the run shows the two suites:

```
## Through the harness

Instructions (per operation):

| case | this |
|---|---:|
| `overhead/empty` | 5.00 |
| `overhead/hash` | 14.00 |
| `overhead/batch` | 9.14 |
...
## Without the harness

Instructions (per operation):

| case | this |
|---|---:|
| `overhead/hash` | 11.00 |
| `overhead/batch` | 9.08 |
```

These numbers come from GCC on x86-64. `overhead/empty` shows the cost of
the harness's loop directly: five instructions per iteration. In
`overhead/hash`, the harness adds three instructions to an operation of
eleven. In `overhead/batch`, the same cost is spread over 64 operations and
adds less than one percent.

## The explorer source

The source of the explorer page is in [explorer](../explorer). It is written
in TypeScript with Preact and Observable Plot. Vite builds it into a single
file, [python/nbench/report/explorer.html](../python/nbench/report/explorer.html),
which is committed to the repository. nbench inserts the report data into
the page's `nbench-data` element, so it needs neither Node nor network
access to generate reports.

```sh
cd explorer
npm ci
npm run dev       # serves the page at http://localhost:5173/?fixture=nalloc
npm run build     # type-checks, builds and installs python/nbench/report/explorer.html
npm test          # runs the analysis tests against test/vectors.json
npx playwright install chromium-headless-shell
npm run e2e       # runs the browser tests and saves screenshots in e2e/screens
```

The development server reads its data from a fixture in
`explorer/public/fixtures`, selected with `?fixture=NAME`. Without it, the
page shows the `example` fixture. To create a fixture from a reports
directory, run `nbench export -o explorer/public/fixtures/NAME.b64`.

The explorer reimplements nbench's analysis and number formatting in
TypeScript. To keep the two in agreement,
[python/tests/vectors.py](../python/tests/vectors.py) generates
`explorer/test/vectors.json` and `explorer/test/scales.json` from the
fixtures, using [python/nbench/analysis.py](../python/nbench/analysis.py) and
[python/nbench/scale.py](../python/nbench/scale.py). The tests on both sides
fail when the committed files are out of date. A change to an analysis or
formatting rule must therefore be made in both Python and TypeScript,
followed by:

```sh
python3 python/tests/vectors.py
```

The source has four parts:

- `src/data` unpacks the packed results into suites, cases and variants.
- `src/analysis` implements the analysis rules.
- `src/state` keeps the view's state in the URL.
- `src/ui` contains the views of the tabs.
