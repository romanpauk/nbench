#
# This file is part of nbench project <https://github.com/romanpauk/nbench>
#
# See LICENSE for license and copyright information
# SPDX-License-Identifier: MIT
#

"""Where results live: versions, the stored form, histories and
archives."""

import contextlib
import io
import json
import math
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from nbench import analysis
from support import document


class Schemas(unittest.TestCase):
    """Every version of results.json that nbench ever wrote keeps loading:
    python/tests/schemas has a document of each."""

    SAMPLES = Path(__file__).parent / "schemas"

    def reports(self, documents):
        d = Path(tempfile.mkdtemp(prefix="nbench-schemas-"))
        self.addCleanup(shutil.rmtree, d)
        for i, doc in enumerate(documents):
            (d / f"run{i}").mkdir()
            (d / f"run{i}" / "results.json").write_text(json.dumps(doc))
        return d

    def test_every_version_loads(self):
        from nbench import store
        from nbench.query import Query
        from nbench.report import dataset

        self.assertTrue(
            (self.SAMPLES / f"results-{store.SCHEMA}.json").exists(),
            "a sample of the current version",
        )
        self.assertEqual(
            sorted(store.STEPS),
            list(range(1, store.SCHEMA)),
            "a step from each version to the next",
        )
        for path in sorted(self.SAMPLES.glob("results-*.json")):
            with self.subTest(path.name):
                d = self.reports([json.loads(path.read_text())])
                h = store.Store(d).history()
                self.assertEqual(len(h.runs), 1)
                q = Query(h)
                self.assertTrue(q.runs()["runs"])
                s = next(s for s in h.suites if s.primary and s.cases)
                self.assertTrue(q.case(s.name, s.cases[0]))
                q.gaps()
                dataset.build(h)

    def test_kept_small_and_read_the_same(self):
        """A run is kept compact, to six digits, without the statistics
        its repetitions give; read back, it is what was written."""
        from nbench import store

        path = self.SAMPLES / "results-1.json"  # as nbench wrote it before
        before = store.load(path)
        assert before is not None
        d = self.reports([])
        after = store.save(d / "results.json", dict(before))
        written = (d / "results.json").read_text()
        self.assertLess(len(written), len(path.read_text()) * 0.7)
        # given back by the repetitions, where every one is kept
        self.assertLess(written.count("_median"), json.dumps(before).count("_median"))
        self.assertEqual(after, store.load(d / "results.json"))

        def close(a, b, where):
            if isinstance(a, dict):
                self.assertEqual(sorted(a), sorted(b), where)
                for k in a:
                    close(a[k], b[k], f"{where}/{k}")
            elif isinstance(a, list):
                self.assertEqual(len(a), len(b), where)
                for i, (x, y) in enumerate(zip(a, b, strict=True)):
                    close(x, y, f"{where}/{i}")
            elif isinstance(a, float):
                fraction = where.endswith(("_spread", "_noise"))
                self.assertTrue(
                    math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-5 if fraction else 0),
                    (where, a, b),
                )
            else:
                self.assertEqual(a, b, where)

        close(before["suites"], after["suites"], "suites")

    def test_a_newer_version_is_left_out_with_a_warning(self):
        from nbench import store

        newer = json.loads((self.SAMPLES / "results-1.json").read_text())
        newer["schema"] = store.SCHEMA + 1
        d = self.reports([newer])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(store.Store(d).runs(), [])
        self.assertIn("newer nbench", err.getvalue())

    def test_what_was_added_since_is_filled(self):
        from nbench import store

        document = json.loads((self.SAMPLES / "results-1.json").read_text())
        for d in [document["metrics"]] + [s["metrics"] for s in document["suites"]]:
            for definition in d.values():
                definition.pop("min_events", None)
                definition.pop("per_op", None)
        document["metrics"]["minor_faults"] = {
            "label": "Page faults",
            "unit": "per pair",
        }
        upgraded = store.upgrade(document)
        assert upgraded is not None
        got = upgraded["metrics"]["minor_faults"]
        self.assertEqual((got["min_events"], got["per_op"]), (10, True))

    def test_a_renamed_metric_is_one_series(self):
        from nbench import store

        old = document(
            ["a"],
            {"x": {"a": {"ns_per_op": 10, "faults": 4, "faults_spread": 0.1}}},
            "a",
        )
        new = document(["a"], {"x": {"a": {"ns_per_op": 10, "pf": 40}}}, "a")
        old["meta"].update(id="r0", date="2026-01-01", machine="box")
        new["meta"].update(id="r1", date="2026-01-02", machine="box")
        new["renamed"] = {"faults": "pf"}
        for doc in (old, new):
            doc["schema"] = store.SCHEMA
        h = store.Store(self.reports([old, new])).history()
        s = h.suite("s")
        assert s is not None
        self.assertNotIn("faults", s.keys)
        self.assertEqual([s.value(0, "pf", e.index) for e in h.entries], [4, 40])
        self.assertEqual(s.value(0, "pf_spread", 0), 0.1)
        self.assertEqual([x.key for x in analysis.changes(h, 1, 0)], ["pf"])

    def test_the_page_reads_the_data_version_nbench_packs(self):
        from nbench.report import dataset

        ts = (
            Path(__file__).parents[2] / "explorer" / "src" / "data" / "schema.ts"
        ).read_text()
        self.assertIn(f"export const SCHEMA = {dataset.SCHEMA};", ts)


class Histories(unittest.TestCase):
    """Runs kept between builds: a history of run files, or an archive."""

    def setUp(self):
        from nbench import store

        self.dir = Path(tempfile.mkdtemp(prefix="nbench-history-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.reports = self.dir / "reports"
        for i, (day, branch, commit, ns) in enumerate(
            [
                ("2026-01-01", "main", "aaaaaaa", 10),
                ("2026-03-01", "main", "bbbbbbb", 11),
                ("2026-03-02", "pr", "ccccccc", 12),
            ]
        ):
            doc = document(["a"], {"x": {"a": {"ns_per_op": ns}}}, "a")
            doc["schema"] = store.SCHEMA
            doc["meta"].update(
                id=f"run{i}",
                date=f"{day} 10:00",
                stamp=f"{day}-100000",
                branch=branch,
                commit=commit,
                machine="ci",
            )
            (self.reports / f"r{i}").mkdir(parents=True)
            store.save(self.reports / f"r{i}" / "results.json", doc)

    def ids(self, path):
        from nbench import store

        return [d["meta"]["id"] for _, d in store.Store(path).runs()]

    def test_add_once_into_a_history_and_an_archive(self):
        from nbench import history, store

        kept = self.dir / "history"
        self.assertEqual(len(history.add([self.reports], kept)), 3)
        self.assertEqual(history.add([self.reports / "r1"], kept), [])
        files = sorted(p.name for p in kept.iterdir())
        self.assertEqual(len(files), 3)
        self.assertTrue(all(f.endswith(".json.zst") for f in files), files)
        archive = self.dir / "history.tar.zst"
        history.add([kept / files[0]], archive)
        history.add([kept, self.reports], archive)
        self.assertEqual(self.ids(archive), ["run0", "run1", "run2"])
        # the same answers from any of them
        values = [
            [s.value(0, "ns_per_op", e.index) for s in h.suites for e in h.entries]
            for h in (store.Store(p).history() for p in (self.reports, kept, archive))
        ]
        self.assertEqual(values[0], values[1])
        self.assertEqual(values[0], values[2])

    def test_prune_by_age_branch_and_count(self):
        from datetime import datetime

        from nbench import history

        for to in (self.dir / "history", self.dir / "history.tar.zst"):
            history.add([self.reports], to)
            now = datetime(2026, 3, 10)
            history.prune(to, days=30, keep=["main"], now=now)
            self.assertEqual(self.ids(to), ["run0", "run1", "run2"])
            history.prune(to, days=30, now=now)
            self.assertEqual(self.ids(to), ["run1", "run2"])
            history.prune(to, runs=1)
            self.assertEqual(self.ids(to), ["run2"])

    def test_import_from_an_archive(self):
        from nbench import history, store

        archive = self.dir / "history.tar.zst"
        history.add([self.reports], archive)
        reports = store.Store(self.dir / "imported")
        made = reports.import_runs([archive])
        self.assertEqual(len(made), 3)
        self.assertTrue(all((d / "results.json").exists() for d in made))
        self.assertEqual(self.ids(self.dir / "imported"), ["run0", "run1", "run2"])
        self.assertEqual(reports.import_runs([archive, self.reports]), [])

    def test_commit_links(self):
        from nbench.meta import commit_url
        from nbench.store import Store

        github = "https://github.com/o/r/commit/{commit}"
        for remote, link in [
            ("git@github.com:o/r.git", github),
            ("https://github.com/o/r", github),
            ("https://x-access-token:SECRET@github.com/o/r.git", github),
            (
                "ssh://git@gitlab.example.com:2222/g/p.git",
                "https://gitlab.example.com/g/p/commit/{commit}",
            ),
            ("git@bitbucket.org:t/r.git", "https://bitbucket.org/t/r/commits/{commit}"),
            ("/home/someone/r", ""),
            ("C:/r", ""),
        ]:
            self.assertEqual(commit_url(remote), link, remote)
        # a run recorded before links: the latest run's
        last = self.reports / "r2" / "results.json"
        document = json.loads(last.read_text())
        document["meta"]["commit_url"] = github
        last.write_text(json.dumps(document))
        h = Store(self.reports).history()
        self.assertEqual(
            [h.commit_url(r.index) for r in h.runs],
            [github.format(commit=c) for c in ("aaaaaaa", "bbbbbbb", "ccccccc")],
        )

    def test_an_archive_is_zstd(self):
        from nbench import history

        with self.assertRaises(history.HistoryError):
            history.add([self.reports], self.dir / "history.tar.gz")

    def test_the_branch_of_a_ci_build(self):
        from unittest import mock

        from nbench.meta import ci_branch

        github = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_REF": "refs/pull/7/merge",
            "GITHUB_REF_NAME": "7/merge",
            "GITHUB_HEAD_REF": "fix",
        }
        with mock.patch.dict(os.environ, github, clear=True):
            self.assertEqual(ci_branch(), "fix")
        push = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_REF_NAME": "main",
        }
        with mock.patch.dict(os.environ, push, clear=True):
            self.assertEqual(ci_branch(), "main")
        with mock.patch.dict(os.environ, {"CI_COMMIT_BRANCH": "dev"}, clear=True):
            self.assertEqual(ci_branch(), "dev")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ci_branch(), "")

    def test_baseline_and_page_of_an_archive(self):
        from nbench import history
        from nbench.cli import baseline_of
        from nbench.report import explorer

        archive = self.dir / "ci" / "history.tar.zst"
        history.add([self.reports], archive)
        new = {"meta": {"id": "new", "machine": "ci"}}
        self.assertEqual(baseline_of(archive, None, new)[1]["meta"]["id"], "run2")
        self.assertEqual(
            baseline_of(archive, "branch:main", new)[1]["meta"]["id"], "run1"
        )
        whole = "aaaaaaa" + "0" * 33
        self.assertEqual(baseline_of(archive, whole, new)[1]["meta"]["id"], "run0")
        page = explorer.write_directory(archive)
        self.assertEqual(page, self.dir / "ci" / "explorer.html")
        self.assertIn("nbench-data", page.read_text())
        page = explorer.write_directory(self.reports, out=self.dir / "p.html")
        from nbench.report import dataset

        found = re.search(r'id="nbench-data"[^>]*>([^<]+)<', page.read_text())
        assert found is not None
        packed = found.group(1)
        self.assertEqual(
            [r["href"] for r in dataset.unpack(packed)["runs"]],
            ["reports/r0/", "reports/r1/", "reports/r2/"],
        )
