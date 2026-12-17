#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""The fixture made here (python/tests/synthetic.py): the page's tests read the
format report/dataset.py writes now."""

import base64
import gzip
import unittest

import synthetic


def unzipped(packed):
    return gzip.decompress(base64.b64decode(packed))


class Synthetic(unittest.TestCase):
    def test_fixture_is_current(self):
        """explorer/public/fixtures/synthetic.b64 is what python/tests/synthetic.py
        packs now, so a change of dataset.py fails until the fixture is written
        again. Compared unzipped: another zlib compresses the same bytes
        to others."""
        self.assertTrue(
            unzipped(synthetic.OUT.read_text()) == unzipped(synthetic.packed()),
            f"{synthetic.OUT.name} is not what dataset.py packs now: run "
            "python3 python/tests/synthetic.py, then python3 python/tests/vectors.py",
        )

    def test_shapes_it_has(self):
        """What the other fixtures lack, as the packed data has it."""
        data = synthetic.dataset.unpack(synthetic.packed())
        thresholds = {r["threshold"] for r in data["runs"]}
        self.assertEqual(thresholds, {0, 0.02, 0.03, 0.05})
        self.assertTrue(data["disagreements"] and data["skipped"])
        s, t = data["suites"]
        self.assertTrue(s["errors"] and s["reps"])
        # fast ran t/1 only, slow t/4 only, consecutive in r0
        frames, cases = t["frames"], t["cell_case"]
        fast, slow = t["entries"][1:3]
        self.assertEqual(
            [data["entries"][fast]["name"], data["entries"][slow]["name"]],
            ["fast", "slow"],
        )
        self.assertEqual(cases[frames[1] : frames[3]], [0, 1])
        # the matrix: each entry's reference in its own cell, icc's none
        refs = {
            e["name"]: data["entries"][e["ref"]]["name"]
            if e["ref"] is not None
            else None
            for e in data["entries"]
            if e["run"] == 2
        }
        self.assertEqual(refs["main[clang]"], "this[clang]")
        self.assertIsNone(refs["main[icc]"])
