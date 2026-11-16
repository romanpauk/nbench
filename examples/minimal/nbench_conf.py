# nbench config of the minimal example: one program of cases, run under two
# builds.
#
#   cmake -S . -B build/a && cmake --build build/a
#   nbench run -C examples/minimal/nbench_conf.py -v a=build/a -v b=build/b
#   nbench run -C examples/minimal/nbench_conf.py -v base=git:main -v new=cmake:
from nbench import Config, Metric, Native, Table, cmake

config = Config(
    name="minimal",
    # -v NAME=DIR: {build} is DIR; git:REF and cmake:OPTIONS build with this
    build=[cmake(targets=["nbench_example"])],
    suites=[
        Native("cases", "{build}/nbench_example",
               quick=["hash", "sum/4096", "parallel/threads:2"],
               min_time={"^latency$": "0.5s"}),
    ],
    metrics=[
        Metric("words_read", "Words read", "/op", better=None,
               section="cache"),
        Metric("mix_*", "mix", "ns", section="time"),
    ],
    views=[Table("Latency of one call", "cases",
                 ["mix_p50_ns", "mix_p99_ns", "mix_p999_ns", "mix_p9999_ns",
                  "mix_max_ns"], cases="^latency$")],
)
