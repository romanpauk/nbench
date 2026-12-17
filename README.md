# nbench

Runner and reports for comparing workloads.

A project describes its workloads (suites of cases) and the things it compares
(variants) in `nbench_conf.py`; nbench runs every case under every variant in
fresh processes, pinned to the host's cores, repeats them, keeps the best
repetition, and writes a report relative to a reference variant. A variant can
be an allocator chosen by `LD_PRELOAD`, a build of a git commit, a CMake option,
a different runner of the same programs, or a compiler.

Two parts:

- `nbench` (Python 3.14+, standard library only): the runner, `nbench run`,
  `ab`, `list`, `report`, `diff`, and `query`: answers from the results, as text
  or JSON, for people, scripts and agents.
- `cpp/include/nbench/bench.hpp` (C++17; header-only, or a static or shared
  library): a harness for cases, with no heap, exceptions, RTTI or C++ library
  code out of line. nbench also runs
  Google Benchmark programs, shell commands, and Python functions.

```sh
pip install git+https://github.com/romanpauk/nbench   # or: uv add --dev git+https://...
nbench run                          # the config's default variants
nbench run -v old=build-a -v new=build-b
nbench run -v base=git:main -v new=cmake:     # builds both with the config's build steps
nbench run --quick --filter 'larson|rolling'
nbench ab -v old=/tmp/old.so -v new=build/libx.so -c 'case/a;case/b' -r 5
nbench diff build/nbench/reports/latest build/nbench/reports/2026-11-16-1200-abc1234
nbench run --machine zen5 --tag governor=performance
nbench import ../ci-artifacts/reports      # runs of other machines, on one page
nbench query changes                # what moved past its noise since the previous run
nbench query explain -s alloc -c 'larson/threads:4' --json
```

## Documentation

- [Configuration](docs/configuration.md): a config's variants, suites, counters
  and metrics
- [Running](docs/running.md): how a run behaves, runs that compare, Windows
  programs from WSL
- [Queries and agents](docs/querying.md): `nbench query` and `nbench mcp`
- [The explorer](docs/explorer.md): the page and its source in `explorer/`
- [CI](docs/ci.md): histories, artifacts and the GitHub workflow
- [The harness](docs/harness.md): the C++ API, its forms, the platform and the
  protocol
- [Tests](docs/tests.md): nbench's own tests, the overhead benchmark and the
  development tools
- [Inside](docs/internals.md): the modules and result versions
