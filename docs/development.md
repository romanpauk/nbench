# Developing nbench

## Building and running the tests

Build the harness and run all tests with CMake and CTest:

```sh
cmake -S . -B build/header -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/header
ctest --test-dir build/header
```

Run only the Python tests:

```sh
PYTHONPATH=python python3 -m unittest discover -s python/tests
```

Tests that require a harness program run only when `NBENCH_EXAMPLE` names
the example program of a build tree, such as `build/header/nbench_example`,
and are skipped otherwise. The `python` CTest test sets it to the example of
its own tree.

A build tree tests only the form selected by its options. Other forms
require separate trees, configured with options such as
`-DNBENCH_HEADER_ONLY=OFF`, `-DNBENCH_FREESTANDING=ON` or
`-DNBENCH_PERF=OFF`; see [Building nbench](building.md).

The tests fetch [ntest](https://github.com/romanpauk/ntest), the sibling
test framework, at a pinned commit. Pass
`-DFETCHCONTENT_SOURCE_DIR_NTEST=PATH` to use a local checkout instead.

## Continuous integration

CI is defined in [.github/workflows/ci.yml](../.github/workflows/ci.yml). It
runs on pushes to `master`, on pull requests, daily and on manual dispatch.
All builds are Release builds. The jobs are:

- `python` runs ruff and mypy, builds the header-only tree, runs the
  `harness` tests and then the Python tests with coverage.
- `linux` and `linux-arm64` build the harness on Ubuntu 26.04 on x86_64 and
  arm64 with GCC 14 and 15 and Clang 20 and 22. Each compiler builds six
  forms: header-only, static, shared, freestanding static, freestanding
  without perf and hosted without perf. Each form runs all CTest tests
  except `python`.
- `mingw-cross` builds a header-only tree with GCC 15 and the MinGW-w64
  cross-compiler and runs the `harness_windows` test.
- `explorer` type-checks and tests the explorer source, checks that the
  committed page matches the source and runs the browser tests.

A failed job uploads the CMake logs and the test output as an artifact. The
`explorer` job also uploads the screenshots and results of the browser
tests.

### The bench workflow

[.github/workflows/bench.yml](../.github/workflows/bench.yml) is nbench's
own instance of the workflow template
[examples/github/bench.yml](../examples/github/bench.yml) and tests the
template on GitHub-hosted runners: the history artifact, the comparison with
the kept branch, the gate and the explorer page. It runs on pull requests
and on pushes to `master`, the kept branch. It differs from the template in
four points. It installs nbench from the checkout, builds `nbench_overhead`
in a Release tree in `build`, passes the config
[.github/bench/nbench_conf.py](../.github/bench/nbench_conf.py) with `-C`
and runs a self-test of the gate after the run.

GitHub-hosted runners provide no hardware counters, and their times vary
with the load of the host. The config therefore gates only metrics that are
available without `perf_event_open` and do not depend on the speed of the
host:

- `minor_faults` of the suite `harness`, which runs the cases of the
  overhead benchmark (see [The overhead benchmark](#the-overhead-benchmark)).
  The measured loops touch no new memory, so the count is 0 at any
  iteration count. `min_events=1000` excludes stray faults of the host.
- `peak_rss_mb` of the suite `harness`, about 1.6 MB. It varies by a few
  hundred KB with the environment of the process, so `abs_tol=1` limits the
  gate to changes of more than 1 MB.
- `work` of the suite `gate`, a Python suite that counts a fixed amount of
  work. The count is exactly reproducible on any host and has a noise of 0.
  With `NBENCH_CI_REGRESS=1`, the suite reports 10% more work.

The suite `raw` of the overhead benchmark reports only hardware counts and
is not part of the config.

[.github/bench/gate-test.sh](../.github/bench/gate-test.sh) tests the gate
against the run just made, so the test does not depend on the history of
earlier builds. It adds that run to an archive in `build/nbench/gate-test`
and runs the suite `gate` with `--out` into the same directory. The runs of
the test thus remain outside the reports directory and never enter the
history. The script checks these conditions:

1. A run with `NBENCH_CI_REGRESS=1` exits with status 1 and lists `work` as
   worse.
2. A following run without the regression exits with status 0, reports the
   failed run as skipped and is compared with the original run.
3. `nbench diff --fail-on regression` exits with status 1 from the clean run
   to the regressed run and with status 0 in the opposite direction.

The self-test also runs locally, after a run of the config:

```sh
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build --target nbench_overhead
nbench run -C .github/bench/nbench_conf.py
.github/bench/gate-test.sh
```

## The tests

### Unit tests

`unit` tests the harness in-process with ntest. The tests are in
`cpp/tests/unit_*.cpp`:

- [unit_line.cpp](../cpp/tests/unit_line.cpp) tests the JSON encoding of
  `Line`: escapes, integers, floating-point numbers, nesting and lines
  longer than its buffer. It also tests the output of `Context`.
- [unit_counters.cpp](../cpp/tests/unit_counters.cpp) tests the counter
  names, the `--counter` specifications, the reasons a specification is
  rejected and the reasons a counter is not counted.
- [unit_histogram.cpp](../cpp/tests/unit_histogram.cpp) tests the buckets
  and quantiles of `Histogram` and the values it reports.
- [unit_platform.cpp](../cpp/tests/unit_platform.cpp) tests the text
  helpers, CPU lists, the clocks, case options and `Policy`, which decides
  when a case has run enough.
- [unit_harness.cpp](../cpp/tests/unit_harness.cpp) tests case registration
  and naming and the run state: fixed and calibrated loops, early loop exit,
  pausing, operations, counts, values and failures. It also runs
  `nbench::main` on its own cases and captures the output of `--list`,
  `--run`, `--filter`, tables, repetitions, threads, reserved keys,
  `--counter` and usage errors.
- [unit_detail.cpp](../cpp/tests/unit_detail.cpp) runs only in header-only
  trees. It tests the table text and the reserved keys, which are visible
  only in a header-only build.

In freestanding trees, `unit` runs only on Linux on x86_64, aarch64 and
riscv64, where the tests capture the output that the harness writes through
its own system calls.

### The harness and its example

These tests run in hosted trees:

- `harness` builds the example with `-fno-exceptions -fno-rtti -nostdlib++`
  and strict warnings. It checks that the example and the library reference
  no allocation functions, exception handling, RTTI or C++ library code, and
  that a shared library has no dependency on the C++ library. Using the
  allocation counter in [cpp/tests/alloc_count.c](../cpp/tests/alloc_count.c),
  it also checks that `--list` and a single-threaded `--run` allocate no
  more than an empty program, and that `--list` gives the case's file and
  line.
- `harness_counters` checks `--counter` with the program
  [cpp/tests/protocol.cpp](../cpp/tests/protocol.cpp): the default
  counters, a subset by name, a raw event, a name given twice and the
  specifications that the program rejects.
- `harness_main` runs a program that obtains `main` from `nbench::main`.
- `harness_no_perf` runs in trees built with `NBENCH_PERF=OFF`. It checks
  that the counters are reported as uncounted with the correct reason.

[cpp/tests/harness_check.py](../cpp/tests/harness_check.py) implements the
`harness` and `harness_counters` checks.

### Library forms and use from other projects

`harness_abi_tag` runs in trees that build a static or shared library with
perf. It checks that a program compiled without perf fails to link against
the library.

`consumer` runs in the header-only tree. It uses
[cpp/tests/consumer.cmake](../cpp/tests/consumer.cmake) to build the project
in [cpp/tests/consumer](../cpp/tests/consumer), which adds nbench with
`add_subdirectory` and with `FetchContent`, in the header-only and the
static form. It checks that nbench installs nothing, fetches nothing, adds
none of its own test targets and builds only the targets the project links.

### Freestanding

`freestanding` builds and runs
[cpp/tests/freestanding.cpp](../cpp/tests/freestanding.cpp), which provides
the hooks. With perf, it counts through `perf_event_open`; without perf, it
counts cycles through its `nbench_cycles` hook. `freestanding_list` checks
its `--list`.

On Linux on x86_64 and aarch64 with perf, freestanding trees also build
[cpp/tests/freestanding_linux.cpp](../cpp/tests/freestanding_linux.cpp),
which uses neither the C library nor the hooks. `freestanding_linux` checks
that it has no undefined symbols except the optional hooks, that it lists
its cases with their file and line, that it reports counters, faults and
memory, and that it accepts `--cpus`.
`freestanding_linux_counters` checks `--counter` in the same way as
`harness_counters`.

### Windows

When `x86_64-w64-mingw32-g++` is found, hosted trees also cross-compile the
example and `cpp/tests/protocol.cpp` for Windows into `windows/` in the
build tree. In a tree that builds a library, the harness is linked
statically. The example is also compiled with `<windows.h>` included first,
to check that the Win32 declarations of the harness are consistent with it.

`harness_windows` checks the symbols of these programs and that they import
only DLLs shipped with Windows. If the host can execute Windows programs,
through WSL interop or Wine, the test also runs them; otherwise, it is
reported as skipped. The Python tests also run the Windows programs when
the host can execute them.

### Python tests

`python` runs the Python tests in [python/tests](../python/tests) with the
example and the protocol program of the build tree:

- `test_parsing.py` tests variants, the parsers of every suite type,
  aggregated repetitions and derived values.
- `test_config.py` tests configs, Git variants, collectors, parsers and
  derivations.
- `test_counters.py` tests counter selection, resolution to perf events and
  counter metrics.
- `test_limits.py` tests run limits, budgets, in-process repetitions and
  calibration in the harness.
- `test_iterations.py` tests iteration reuse, selections, baselines,
  exclusions from comparison and gate output.
- `test_baselines.py` tests the baseline of each case under `--baseline
  previous`: a run of some cases after a full run, runs of other cases and
  then of all of them, a case added after the last full run, a failed gate
  passed over per case, and a run with no earlier run.
- `test_guard.py` tests timeouts and memory limits.
- `test_listing.py` tests the listing of `--list` and `nbench list --json`,
  the error for a program of another protocol version, the source
  locations of the protocol program, cases selected by name and the case
  outcomes of `nbench run --json`.
- `test_analysis.py` tests gaps, changes and explanations, and checks that
  the explorer test vectors are up to date.
- `test_store.py` tests result versions, the stored form, histories and
  archives.
- `test_synthetic.py` checks that the synthetic explorer fixture matches the
  output of [python/tests/synthetic.py](../python/tests/synthetic.py).
- `test_end_to_end.py` runs `nbench run`, `report`, `diff`, `import`,
  `query`, `mcp` and background jobs on a small project.

## Development tools

The development tools are pinned in the `dev` group of
[pyproject.toml](../pyproject.toml). nbench itself depends only on the
Python standard library.

```sh
uv sync --group dev
uv run ruff check python cpp/tests .github/bench    # lint
uv run ruff format python cpp/tests .github/bench   # format
uv run mypy                                         # type-check
uv run coverage run -m unittest discover -s python/tests
uv run coverage combine
uv run coverage report                              # fails below 80% branch coverage
uv run pre-commit install                           # run the checks before each commit
```

mypy checks the package, the tests and `cpp/tests/harness_check.py`. The
core modules through which every reader of results passes, such as `store`,
`model`, `analysis` and `query`, must be fully typed. Coverage includes the
nbench processes that the tests start.

## The overhead benchmark

[examples/overhead/bench.cpp](../examples/overhead/bench.cpp) measures the
cost of the harness and is itself run by nbench. The file is built twice.
As `nbench_overhead`, it is an nbench program with three cases:

- `overhead/empty` has an empty loop.
- `overhead/hash` runs one hash mix per iteration.
- `overhead/batch` runs 64 mixes per iteration, as 64 operations.

As `nbench_overhead_raw`, compiled with `-DOVERHEAD_RAW`, it runs the same
`hash` and `batch` loops without the harness and counts them with
`nbench::Counters`.
[examples/overhead/nbench_conf.py](../examples/overhead/nbench_conf.py) runs
both programs as two suites and reports instructions per operation. In
build trees with perf, the `overhead` CTest test runs it and writes the
reports to `build/overhead/reports`. To run it manually, use a Release
build:

```sh
nbench run -C examples/overhead/nbench_conf.py -v this=build/header
```

The `report.md` of the run shows both suites:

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

These numbers were produced by GCC on x86-64. `overhead/empty` shows the
cost of the harness loop directly: five instructions per iteration. In
`overhead/hash`, the harness adds three instructions to an operation of
eleven. In `overhead/batch`, the same cost is amortized over 64 operations
and amounts to less than one percent.

## The explorer source

The source of the explorer page is in [explorer](../explorer). It is
written in TypeScript with Preact and Observable Plot. Vite bundles it into
a single file,
[python/nbench/report/explorer.html](../python/nbench/report/explorer.html),
which is committed to the repository. nbench embeds the report data in the
`nbench-data` element of the page and thus requires neither Node nor
network access to generate reports.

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
`explorer/public/fixtures`, selected with `?fixture=NAME`, and defaults to
the `example` fixture. `nbench export -o explorer/public/fixtures/NAME.b64`
creates a fixture from a reports directory.

The explorer reimplements the analysis and number formatting of nbench in
TypeScript. To keep both implementations consistent,
[python/tests/vectors.py](../python/tests/vectors.py) generates
`explorer/test/vectors.json` and `explorer/test/scales.json` from the
fixtures, using [python/nbench/analysis.py](../python/nbench/analysis.py)
and [python/nbench/scale.py](../python/nbench/scale.py). The tests on both
sides fail when the committed files are out of date. A change to an
analysis or formatting rule must therefore be made in both Python and
TypeScript and followed by:

```sh
python3 python/tests/vectors.py
```

The source has four parts:

- `src/data` unpacks the packed results into suites, cases and variants.
- `src/analysis` implements the analysis rules.
- `src/state` stores the view state in the URL.
- `src/ui` contains the tab views.
