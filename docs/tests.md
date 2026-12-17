# Tests

```sh
cmake -S . -B build && cmake --build build && ctest --test-dir build
PYTHONPATH=python python3 -m unittest discover -s python/tests
```

A build tree's tests check the form its options choose, and no other; CI
builds a tree of each (header-only, static, shared, freestanding static,
freestanding without perf, without perf):

```sh
cmake -S . -B build/static -DNBENCH_HEADER_ONLY=OFF && cmake --build build/static
ctest --test-dir build/static
```

`consumer` uses nbench as another project does (`cpp/tests/consumer`), by
`add_subdirectory` and `FetchContent`, header-only and static: it builds and
runs, installs nothing of nbench, registers none of its tests, and builds no
library nothing links. Only the header-only tree runs it.

`unit` tests the harness's C++ in its process (`cpp/tests/unit_*.cpp`), with
[ntest](https://github.com/romanpauk/ntest), nbench's sibling, which the
tests alone fetch (pinned; `-DFETCHCONTENT_SOURCE_DIR_NTEST=PATH` takes a
checkout instead): `Line`'s JSON (escapes, integers, reals of 15 digits,
nesting, lines longer than its buffer), `Context`, `Counters`' names and
specs and why one is refused or not counted, `Histogram`'s buckets and
quantiles, `Policy`, a run's `State` (its loop, fixed or calibrated, left
early, paused; operations, counts and values; failures), the case options
and names, the platform's text and CPU lists, and `nbench::main` of cases of
its own: `--list`, `--run`, `--filter`, the table, repetitions, threads, the
keys a case may not take, `--counter` and every usage error, its output
captured by pipes. Of every form, freestanding on Linux (x86_64, aarch64,
riscv64); header-only, `namespace detail`'s text and reserved keys too.

Hosted, `harness` builds the example with `-fno-exceptions -fno-rtti
-nostdlib++` and strict warnings, checks its undefined symbols (and the
library's, and that a shared one needs no C++ library) and counts its
allocations; `harness_counters` checks `--counter`; `harness_main` runs cases
of `nbench::main`'s main; `harness_abi_tag` (a library, with perf) that a
program compiled without perf does not link with it; `harness_no_perf`
(without perf) that the counters are said uncounted. Freestanding,
`freestanding` builds a program with hooks and runs it, counting with perf or,
without, by its hooks; `freestanding_linux` checks the one without the C
library (x86_64 and aarch64 Linux, with perf): no undefined symbol, perf's
counters, faults, memory and `--cpus`, and `freestanding_linux_counters` its
`--counter` as `harness_counters` does. Where `x86_64-w64-mingw32-g++` is
found, a hosted tree makes the example and `cpp/tests/protocol.cpp` for Windows
too (`build/windows/*.exe`, the example also after `<windows.h>`; a tree of a
library links the harness static), and `harness_windows` checks the example's
undefined symbols (and the harness's object's) and the DLLs it imports, and
runs it where the host runs Windows programs (WSL, Wine), else is skipped; the
Python tests run the Windows builds as they run the Linux ones, and `nbench
run` of them from WSL;
`python` runs the runner end to end on commands, a Python suite and the example,
checks the results packed in its pages, and runs the cases at the protocol's
edges of `cpp/tests/protocol.cpp`.

The development tools are pinned in `pyproject.toml` (the `dev` group; nbench
itself needs only the standard library):

```sh
uv sync --group dev
uv run ruff check python cpp/tests && uv run ruff format python cpp/tests   # lint, format
uv run mypy                       # types: the core (store, model, analysis,
                                  # query, history) annotated throughout
uv run coverage run -m unittest discover -s python/tests && uv run coverage combine \
  && uv run coverage report       # branches, nbench's own processes too; 80% at least
uv run pre-commit install         # the same before each commit
```

`overhead` measures nbench's own cost with nbench itself: `examples/overhead/bench.cpp`
is built twice, as a program of cases (`overhead/empty`, one mix per iteration,
64 mixes per iteration) and with the same loops without the harness
(`-DOVERHEAD_RAW`); `examples/overhead/nbench_conf.py` runs both as two suites,
"Through the harness" and "Without the harness", and reports their
instructions per operation. Run it with
`nbench run -C examples/overhead/nbench_conf.py` (or
`PYTHONPATH=python python3 -m nbench run -C examples/overhead/nbench_conf.py`).

`.github/workflows/ci.yml` runs all of these on changes and daily: the
harness's tests in a tree of each form, by GCC 14/15 and Clang 20/22 on Ubuntu
26.04 x86_64 and arm64, a MinGW-w64 cross build's Windows checks, and the
explorer's types, tests, build (the committed page must be what the source
builds) and browser tests.
