"""Variants: the things a run compares (allocators, builds, runners,
compilers), as substitutions into commands, an environment and steps that
prepare them."""

import copy
import hashlib
import io
import json
import re
import shlex
import shutil
import subprocess
import tarfile
from pathlib import Path

PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


class Missing(Exception):
    """A template names a placeholder this variant does not provide."""

    def __init__(self, name):
        super().__init__(f"no {{{name}}}")
        self.name = name


def expand(text, values, known=()):
    """text with every {name} that values holds replaced, repeatedly, so a
    value may name others. Braces that are not a known placeholder ({print
    $1} in awk) stay as they are; a known one without a value raises
    Missing."""
    text = str(text)
    for _ in range(8):
        changed = PLACEHOLDER.sub(
            lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0),
            text,
        )
        if changed == text:
            break
        text = changed
    for found in PLACEHOLDER.finditer(text):
        if found.group(1) in known and found.group(1) not in values:
            raise Missing(found.group(1))
    return text


class Variant:
    """One thing to compare.

    name       the column in reports, and how -v and the reference name it
    env        variables to set; None unsets one
    artifact   a file to identify in the report (hash, package)
    prepare    steps run once before the run (worktree, cmake); each returns
               substitutions ({tree}, {build})
    verify     verify(context) or verify(context, variant) -> None, True,
               or an error: checks what the program reported about itself
               ({"allocation_provider": ...})
    parse      a parser of every suite that has none of its own (a
               Command suite without parse=): a runner's stats line; or
               {suite name: parser} replacing a suite's parser for this
               variant, for runners whose output differs, where "*" is
               the parser of every suite that has none of its own
    resources  names no two running jobs share ({"gpu"})
    dims       what the variant is, as dimensions the explorer compares and
               trends by ({"allocator": "jemalloc", "compiler": "clang++"});
               the matrix's keys and git:REF's ref are added
    requires   a command (a template, run with the variant's environment)
               that must succeed, or a callable returning true, for the
               variant to take part
    **subst    substitutions into commands: Variant("old", build="b/old")
    """

    def __init__(
        self,
        name,
        *,
        env=None,
        artifact=None,
        prepare=(),
        verify=None,
        parse=None,
        resources=(),
        requires=None,
        dims=None,
        **subst,
    ):
        self.name = self.base = name
        self.cell = {}
        self.dims = {k: str(v) for k, v in (dims or {}).items()}
        self.env = dict(env or {})
        self.artifact = artifact
        self.prepare = (
            list(prepare) if isinstance(prepare, (list, tuple)) else [prepare]
        )
        self.verify = verify
        self.parse = (
            dict(parse or {})
            if parse is None or isinstance(parse, dict)
            else {"*": parse}
        )
        self.resources = frozenset(resources)
        self.requires = requires
        self.subst = {k: str(v) for k, v in subst.items()}

    def resolve(self, text):
        """text with this variant's substitutions, once the run has prepared
        it (variant.values)."""
        return expand(text, getattr(self, "values", self.subst))

    def in_cell(self, cell):
        """This variant in one cell of the config's matrix."""
        crossed = copy.copy(self)
        crossed.cell = dict(cell)
        crossed.dims = {**self.dims, **{k: str(v) for k, v in cell.items()}}
        crossed.subst = {**self.subst, **cell}
        crossed.name = f"{self.base}[{','.join(map(str, cell.values()))}]"
        return crossed

    def __repr__(self):
        return f"Variant({self.name!r})"


def plain(name, value):
    """The variant of -v NAME=VALUE when the config has no factory: VALUE is
    {value} and {build}, and the artifact when it is a file."""
    artifact = value if value and Path(value).is_file() else None
    return Variant(name, artifact=artifact, value=value, build=value)


class Context:
    """Where prepare steps work: the project root and a cache of trees and
    builds kept between runs."""

    def __init__(self, root, cache, log):
        self.root, self.cache, self.log = Path(root), Path(cache), log

    def run(self, command, cwd=None):
        self.log.write(f"$ {shlex.join(map(str, command))}\n")
        self.log.flush()
        result = subprocess.run(
            list(map(str, command)), cwd=cwd, stdout=self.log, stderr=subprocess.STDOUT
        )
        if result.returncode != 0:
            raise PrepareError(
                f"{shlex.join(map(str, command))} failed "
                f"(exit {result.returncode}); see "
                f"{self.log.name}"
            )


class PrepareError(Exception):
    pass


class Worktree:
    """The tree of a git commit of the project, extracted once into the
    cache with git archive: the repository is left as it is. {tree} and
    {commit}. Submodules are not included."""

    def __init__(self, ref):
        self.ref = ref

    def __call__(self, ctx, subst):
        found = subprocess.run(
            [
                "git",
                "-C",
                str(ctx.root),
                "rev-parse",
                "--verify",
                f"{self.ref}^{{commit}}",
            ],
            capture_output=True,
            text=True,
        )
        if found.returncode != 0:
            raise PrepareError(f"no commit {self.ref}: {found.stderr.strip()}")
        sha = found.stdout.strip()
        path = ctx.cache / "trees" / sha[:12]
        if not (path / ".nbench-tree").exists():
            archive = subprocess.run(
                ["git", "-C", str(ctx.root), "archive", "--format=tar", sha],
                capture_output=True,
            )
            if archive.returncode != 0:
                raise PrepareError(f"git archive {sha[:12]} failed")
            if path.exists():
                shutil.rmtree(path)
            path.mkdir(parents=True)
            with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
                tar.extractall(path, filter="data")
            (path / ".nbench-tree").write_text(sha + "\n")
        return {"tree": str(path), "commit": sha[:12]}


class CMake:
    """Configure and build with CMake. {build}.

    source      the source tree, a template; {tree} when a worktree step
                came before, else the project root
    options     configure arguments (-DNAME=VALUE)
    preset      a configure preset, run in the source tree; build_dir is then
                where the preset builds, relative to the source
    targets     what to build; everything when empty

    Without a preset the build directory is in the cache, one per source,
    commit and options, and is kept: a later run builds incrementally."""

    def __init__(
        self,
        source=None,
        options=(),
        preset=None,
        build_dir=None,
        targets=(),
        build_type="Release",
    ):
        if preset and not build_dir:
            raise ValueError("cmake(preset=...) needs build_dir")
        self.source, self.options, self.preset = source, list(options), preset
        self.build_dir, self.targets = build_dir, list(targets)
        self.build_type = build_type

    def extended(self, options):
        more = copy.copy(self)
        more.options = self.options + list(options)
        return more

    def __call__(self, ctx, subst):
        source = Path(
            expand(self.source, subst) if self.source else subst.get("tree", ctx.root)
        )
        options = [expand(o, subst) for o in self.options]
        if self.preset:
            build = source / expand(self.build_dir, subst)
            ctx.run(["cmake", "--preset", self.preset, *options], cwd=source)
        else:
            key = hashlib.sha256(
                json.dumps(
                    [
                        str(source.resolve()),
                        subst.get("commit", ""),
                        options,
                        self.build_type,
                    ]
                ).encode()
            ).hexdigest()[:12]
            build = ctx.cache / "builds" / key
            generator = (
                ["-G", "Ninja"]
                if shutil.which("ninja") and not (build / "CMakeCache.txt").exists()
                else []
            )
            ctx.run(
                [
                    "cmake",
                    "-S",
                    source,
                    "-B",
                    build,
                    *generator,
                    f"-DCMAKE_BUILD_TYPE={self.build_type}",
                    *options,
                ]
            )
        targets = ["--target", *self.targets] if self.targets else []
        ctx.run(["cmake", "--build", build, *targets])
        return {"build": str(build)}


def worktree(ref):
    return Worktree(ref)


def cmake(
    source=None,
    options=(),
    preset=None,
    build_dir=None,
    targets=(),
    build_type="Release",
):
    return CMake(source, options, preset, build_dir, targets, build_type)


def from_spec(name, value, factory, build):
    """The variant of -v NAME=VALUE.

    git:REF      the commit's tree, built by the config's build steps; the
                 factory gets "{build}" (or "{tree}" without build steps)
    cmake:OPTS   the project root built with these configure options added
                 to the config's cmake step; the factory gets "{build}"
    anything     passed to the factory as it is
    """
    build = list(build or [])
    if value.startswith("git:"):
        steps = [worktree(value[4:]), *build]
        variant = factory(name, "{build}" if build else "{tree}")
        variant.dims.setdefault("ref", value[4:])
    elif value.startswith("cmake:"):
        options = shlex.split(value[6:])
        steps = [s.extended(options) for s in build if isinstance(s, CMake)]
        steps = steps or [cmake(options=options)]
        variant = factory(name, "{build}")
        variant.dims.setdefault("options", value[6:])
    else:
        return factory(name, value)
    variant.prepare = steps + variant.prepare
    return variant
