# nbench

nbench measures and compares workloads. A project describes its suites of
cases and the variants it compares in `nbench_conf.py`. nbench runs each case
under each variant in a fresh process, pins processes to cores, repeats the
run, keeps the best repetition, and writes a report relative to a reference
variant. A variant can be a build from a Git commit, a build with different
CMake options, a different implementation selected through `LD_PRELOAD`, a
different runner, or a different compiler.

nbench has two parts:

- `nbench` (Python 3.14+, standard library only): the runner and reports.
  Commands include `run`, `ab`, `list`, `report`, `diff`, and `query`.
- `cpp/include/nbench/bench.hpp` (C++17, header-only or static/shared library):
  the benchmark harness. It does not allocate, throw, use RTTI, or call C++
  runtime code out of line. nbench can also run Google Benchmark programs,
  shell commands, and Python functions.

```sh
pip install git+https://github.com/romanpauk/nbench   # or: uv add --dev git+https://...
nbench run                                          # default variants from the config
nbench run -v old=build-a -v new=build-b
nbench run -v base=git:main -v new=cmake:           # build both using the config's build steps
nbench run --quick --filter 'larson|rolling'
nbench ab -v old=/tmp/old.so -v new=build/libx.so -c 'case/a;case/b' -r 5
nbench diff build/nbench/reports/latest build/nbench/reports/2026-11-16-1200-abc1234
nbench run --machine zen5 --tag governor=performance
nbench import ../ci-artifacts/reports               # import runs from other machines
nbench query changes                                # changes past their noise since the previous run
nbench query explain -s alloc -c 'larson/threads:4' --json
```

## Documentation

- [Configuration](docs/configuration.md): config files, variants, suites,
  counters, and metrics
- [Running](docs/running.md): run behavior, calibration, comparisons, and
  Windows programs from WSL
- [Queries and agents](docs/querying.md): `nbench query` and `nbench mcp`
- [The explorer](docs/explorer.md): the HTML report and its source in
  `explorer/`
- [CI](docs/ci.md): run histories, CI artifacts, and the GitHub Actions workflow
- [The harness](docs/harness.md): the C++ API, build forms, platform support,
  and output protocol
- [Tests](docs/tests.md): nbench's tests, the overhead benchmark, and
  development tools
- [Inside](docs/internals.md): package layout and result format versions
