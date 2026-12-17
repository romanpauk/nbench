# Tests

```sh
cmake -S . -B build && cmake --build build && ctest --test-dir build
PYTHONPATH=python python3 -m unittest discover -s python/tests
```

Each build tree tests the form selected by its CMake options, not all forms.
CI builds a separate tree for each supported form: header-only, static,
shared, freestanding static, freestanding without perf, and hosted without
perf.

```sh
cmake -S . -B build/static -DNBENCH_HEADER_ONLY=OFF && cmake --build build/static
ctest --test-dir build/static
```

`consumer` checks nbench used as a dependency (`cpp/tests/consumer`), through
both `add_subdirectory` and `FetchContent`, in header-only and static
configurations. It verifies that nbench installs nothing, builds no libraries
that the project does not link, and registers none of its own tests. Only the
header-only tree runs this test.

`unit` tests the C++ harness in-process (`cpp/tests/unit_*.cpp`) using
[ntest](https://github.com/romanpauk/ntest), nbench's sibling project, which is
fetched only when building tests (pinned to a specific commit;
`-DFETCHCONTENT_SOURCE_DIR_NTEST=PATH` uses a local checkout instead). Coverage
includes `Line` JSON encoding (escapes, integers, 15-digit floats, nesting,
overlong lines), `Context`, counter names/specifications and refusal reasons,
`Histogram` buckets and quantiles, `Policy`, run `State` behavior (fixed and
calibrated loops, early exit, pause/resume, operations, counts, values,
failures), case options and names, platform text and CPU list parsing, and
`nbench::main` cases: `--list`, `--run`, `--filter`, table output, repetitions,
threads, reserved keys, `--counter`, and usage errors, with output captured
through pipes. It runs for every form that supports Linux freestanding builds
(x86_64, aarch64, riscv64); header-only builds additionally test `namespace
detail` text and reserved keys.

Hosted harness tests:

- `harness`: builds the example with `-fno-exceptions -fno-rtti -nostdlib++`
  and strict warnings, checks undefined symbols and allocations, and verifies
  that a shared library needs no C++ library.
- `harness_counters`: exercises `--counter`.
- `harness_main`: runs cases provided by `nbench::main`.
- `harness_abi_tag` (built library with perf): verifies that a program compiled
  without perf fails to link against a library built with perf.
- `harness_no_perf` (built without perf): verifies uncounted counter reasons.
- `harness_windows` (when `x86_64-w64-mingw32-g++` is available): builds the
  example and `cpp/tests/protocol.cpp` for Windows (`build/windows/*.exe`,
  including an example compiled after `<windows.h>`; library builds link the
  harness statically), checks undefined symbols and imported DLLs, and runs the
  programs where the host supports Windows binaries (WSL interop or Wine).
  Otherwise the test is skipped. Python tests also run the Windows binaries when
  the host can execute them.

Freestanding tests:

- `freestanding`: builds a program using hooks and runs it, counting through
  perf or through its hooks when perf is disabled.
- `freestanding_linux` (x86_64 and aarch64 Linux with perf): tests the build
  with no C library and no hooks, its own `_start`, and `-nostdlib -static`;
  verifies undefined symbols, perf counters, faults, memory, and `--cpus`.
- `freestanding_linux_counters`: exercises `--counter` as in
  `harness_counters`.

`python` runs the Python tests end-to-end on commands, Python suites, and the
example; checks packed explorer data; and runs protocol edge cases from
`cpp/tests/protocol.cpp` against the built programs.

## Development tools

Development tools are pinned in `pyproject.toml` (`dev` group); nbench itself
requires only the standard library.

```sh
uv sync --group dev
uv run ruff check python cpp/tests && uv run ruff format python cpp/tests   # lint, format
uv run mypy                       # types for the typed core
uv run coverage run -m unittest discover -s python/tests && uv run coverage combine \
  && uv run coverage report       # branch coverage of nbench and subprocesses; minimum 80%
uv run pre-commit install         # run the same checks before each commit
```

## Overhead benchmark

`examples/overhead/bench.cpp` measures nbench's own cost and is run by nbench
itself. It is built twice: once as an nbench program with `overhead/empty`, a
one-mix case (`overhead/hash`), and a 64-mix case (`overhead/batch`), and once
with `-DOVERHEAD_RAW` using the same loops without the harness.
`examples/overhead/nbench_conf.py` runs both programs as two suites, "Through
the harness" and "Without the harness", and reports instructions per operation.

```sh
nbench run -C examples/overhead/nbench_conf.py
# or: PYTHONPATH=python python3 -m nbench run -C examples/overhead/nbench_conf.py
```

`overhead/empty` reports the harness loop cost per iteration directly (about
five instructions per iteration on x86-64). The `hash` and `batch` cases show
that the per-iteration cost is amortized over operations: one mix is affected
noticeably, while 64 mixes per iteration amortize it below one percent.

## nbench's own CI

`.github/workflows/ci.yml` runs on pushes to `master`, pull requests, a daily
schedule, and manual dispatch. It runs the Python checks, tests every harness
form with GCC 14/15 and Clang 20/22 on Ubuntu 26.04 x86_64 and arm64, builds the
MinGW-w64 cross-compiled Windows programs and checks their symbols, and runs
the explorer type checks, unit tests, build consistency check, and Playwright
browser tests. Failure artifacts include CMake logs and test output, plus
explorer screenshots and test results on failure.
