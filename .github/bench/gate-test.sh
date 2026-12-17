#!/usr/bin/env bash
#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

# Tests the regression gate of nbench run and nbench diff with the suite
# `gate` of .github/bench/nbench_conf.py, whose metric is exactly
# reproducible on any host.
#
# The baseline is the latest run of the config, build/nbench/reports/latest,
# so that the test does not depend on runs of earlier builds. The runs of the
# test are written with --out to build/nbench/gate-test, outside the reports
# directory, so that they never enter the history.
#
# The test asserts that:
# - a run with NBENCH_CI_REGRESS=1 fails --fail-on regression and names the
#   metric `work` as worse,
# - a following run without the regression passes, skips the failed run and
#   is compared with the baseline,
# - nbench diff --fail-on regression fails from the clean run to the
#   regressed run and passes in the other direction.
#
#   .github/bench/gate-test.sh
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
config=$root/.github/bench/nbench_conf.py
latest=$root/build/nbench/reports/latest
out=$root/build/nbench/gate-test

fail() {
  echo "gate-test: $*" >&2
  exit 1
}

# Runs a command, shows and keeps its output in $out/$1.log and fails unless
# it exits with status $2.
expect() {
  local name=$1 want=$2 got=0
  shift 2
  echo "gate-test: $name: $*"
  "$@" >"$out/$name.log" 2>&1 || got=$?
  cat "$out/$name.log"
  [ "$got" -eq "$want" ] || fail "$name: exit status $got, expected $want"
}

# Fails unless the output of command $1 has a line that matches $2.
contains() {
  grep -Eq -- "$2" "$out/$1.log" || fail "$1: no line matches '$2'"
}

id_of() {
  python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["meta"]["id"])' \
    "$1/results.json"
}

[ -d "$latest" ] || fail "no run in $latest to use as the baseline"
baseline=$(realpath "$latest")
rm -rf "$out"
mkdir -p "$out"
nbench history add "$baseline" --to "$out/history.tar.zst"
base_id=$(id_of "$baseline")

expect regressed 1 env NBENCH_CI_REGRESS=1 \
  nbench run -C "$config" -s gate --out "$out/regressed" \
  --baseline "$out/history.tar.zst" --fail-on regression
contains regressed "^the baseline: run $base_id,"
contains regressed '^ +worse +gate/work \[[^]]+\] work: '
contains regressed '^nbench: the gate failed'
regressed_id=$(id_of "$out/regressed")

nbench history add "$out/regressed" --to "$out/history.tar.zst"

expect clean 0 \
  nbench run -C "$config" -s gate --out "$out/clean" \
  --baseline "$out/history.tar.zst" --fail-on regression
contains clean "^the baseline: run $base_id,"
contains clean "^skipped $regressed_id: its gate failed$"

expect diff-regressed 1 \
  nbench diff "$out/clean" "$out/regressed" --fail-on regression --fail-metrics work
contains diff-regressed '^ +worse +gate/work \[[^]]+\] work: '

expect diff-clean 0 \
  nbench diff "$out/regressed" "$out/clean" --fail-on regression --fail-metrics work

echo "gate-test: passed"
