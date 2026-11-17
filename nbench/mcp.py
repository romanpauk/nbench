"""nbench mcp: the questions of query.py as tools of a Model Context Protocol
server, for agents. It speaks JSON-RPC over stdin and stdout (the stdio
transport), with the standard library alone, and only reads: it answers
from the reports directory as it is at each call, so runs made while it
runs are there. With --allow-run it also measures: start_run and start_ab
start jobs (jobs.py), which build and run the project's code.

    claude mcp add nbench -- nbench mcp          (from the project's root)

Each tool is a Query method; its input schema comes from the method's
parameters (PARAMETERS describes each) and its description from the
method's docstring, so the tools cannot drift from the queries."""

import inspect
import json
import sys
from importlib import metadata
from pathlib import Path

from .jobs import JobError, Jobs
from .query import Query, QueryError
from .store import Store

# the protocol versions this server speaks, the latest first
VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"]

RUN = ("latest, latest-full, previous (the latest earlier run on the same "
       "machine and branch), -1/-2... (from the latest), a run id or commit "
       "prefix, or branch:NAME / machine:NAME")
PARAMETERS = {
    "run": ({"type": "string"}, f"The run: {RUN}."),
    "against": ({"type": "string"}, f"The run compared with: {RUN}."),
    "suite": ({"type": "string"}, "A suite's name (runs lists them)."),
    "case": ({"type": "string"}, "A case's name in the suite."),
    "metric": ({"type": "string"}, "A metric key (default: the suite's "
                                   "primary metric)."),
    "variant": ({"type": "string"}, "A variant's name (default: the "
                                    "reference)."),
    "verdict": ({"type": "string", "enum": ["worse", "better", "changed"]},
                "Only changes of this verdict."),
    "min_ratio": ({"type": "number"}, "Only gaps at least this many times "
                                      "worse."),
    "metrics": ({"type": "array", "items": {"type": "string"}},
                "Only these metrics: keys or patterns (phase/*)."),
    "dim": ({"type": "string"}, "The dimension to compare by: variant, a "
                                "matrix axis (compiler), machine, branch, "
                                "commit, a tag, or run."),
    "base": ({"type": "string"}, "The dimension's value compared with."),
    "held": ({"type": "array", "items": {"type": "string"}},
             "Dimensions held equal (default: what the variant is, not "
             "what the run is)."),
    "mode": ({"type": "string", "enum": ["base", "norm"]},
             "base: against the baseline's value; norm: each first against "
             "its own run's reference (for times of different machines or "
             "sessions)."),
    "machine": ({"type": "string"}, "Only runs of this machine."),
    "branch": ({"type": "string"}, "Only runs of this branch."),
    "last": ({"type": "integer", "minimum": 1}, "Only the last N runs."),
    "quick": ({"type": "boolean"}, "Quick runs too."),
    "limit": ({"type": "integer", "minimum": 1}, "At most this many items."),
    "offset": ({"type": "integer", "minimum": 0}, "Items from this one on."),
    # measuring (--allow-run)
    "variants": ({"type": "array", "items": {"type": "string"}},
                 "Variants, NAME=VALUE each, as nbench run -v takes them."),
    "cases": ({"type": "array", "items": {"type": "string"}, "minItems": 1},
              "Case names (or SUITE/NAME)."),
    "suites": ({"type": "string"}, "A regular expression of suites to run."),
    "filter": ({"type": "string"}, "A regular expression of cases to run "
                                   "(name or suite/name)."),
    "repetitions": ({"type": "integer", "minimum": 1}, "Repetitions of each "
                                                       "case."),
    "reference": ({"type": "string"}, "The variant the others are compared "
                                      "with."),
    "tags": ({"type": "array", "items": {"type": "string"}},
             "Dimensions of the run, KEY=VALUE each (governor=performance)."),
    "id": ({"type": "string"}, "A job's id."),
}
# a parameter that means something else to a tool than to the queries
OVERRIDES = {("start_run", "quick"): "Only the suites' quick cases, with "
                                     "the config's quick repetitions."}
TOOLS = ["runs", "changes", "gaps", "case", "trend", "compare", "explain"]
JOB_TOOLS = ["start_run", "start_ab", "job", "jobs", "cancel_job"]
INSTRUCTIONS = (
    "Benchmark results of this project, measured by nbench: runs of suites "
    "of cases under variants (builds, allocators, compilers...), each "
    "metric of each case under each variant. Start with runs (what has "
    "been measured), then changes (what moved past its noise since the "
    "previous run) or gaps (where the reference is behind another "
    "variant). case shows one case, trend a metric over runs, compare a "
    "metric along a dimension, explain why a metric moved and the nbench "
    "ab command that confirms it. A change is real only past its noise "
    "and its repetitions' spread; say so when it is not. Each answer's "
    "view is the explorer page showing it, to link for a person.")
MEASURING = (
    " start_run and start_ab measure: they build and run the project's "
    "code in the background, one at a time, and can take a long time; "
    "poll job, then ask about the run it made.")


def describe(name):
    """The MCP tool of a Query method, or of a Jobs method (measuring)."""
    method = getattr(Jobs if name in JOB_TOOLS else Query, name)
    properties, required = {}, []
    for p in list(inspect.signature(method).parameters.values())[1:]:
        if p.name not in PARAMETERS:
            continue  # for scripts only (mapping, threshold)
        schema, text = PARAMETERS[p.name]
        text = OVERRIDES.get((name, p.name), text)
        properties[p.name] = {**schema, "description": text}
        if p.default is inspect.Parameter.empty:
            required.append(p.name)
    doc = inspect.cleandoc(method.__doc__ or name)
    return {"name": name, "description": " ".join(doc.split()),
            "inputSchema": {"type": "object", "properties": properties,
                            "required": required,
                            "additionalProperties": False},
            "annotations": ({"readOnlyHint": True, "openWorldHint": False}
                            if name in TOOLS or name in ("job", "jobs") else
                            {"readOnlyHint": False, "destructiveHint": False,
                             "openWorldHint": False})}


def version():
    try:
        return metadata.version("nbench")
    except metadata.PackageNotFoundError:
        return "0"


class Server:
    """Answers one message at a time; the history is read again when the
    reports directory's runs change."""

    def __init__(self, directory, jobs=None):
        self.directory = Path(directory)
        self.jobs = jobs        # measuring, when allowed
        self.tools = TOOLS + (JOB_TOOLS if jobs else [])
        self.protocol = VERSIONS[0]
        self._query = None
        self._seen = None

    def query(self):
        seen = Store(self.directory).signature()
        if self._query is None or seen != self._seen:
            self._query = Query(Store(self.directory).history(),
                                self.directory / "explorer.html")
            self._seen = seen
        return self._query

    def handle(self, message):
        """The response to a message (None for a notification)."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return error(None, -32600, "not a JSON-RPC 2.0 message")
        ident, method = message.get("id"), message.get("method")
        params = message.get("params") or {}
        if ident is None:
            return None  # a notification: initialized, cancelled
        try:
            if method == "initialize":
                asked = params.get("protocolVersion")
                self.protocol = asked if asked in VERSIONS else VERSIONS[0]
                return result(ident, {
                    "protocolVersion": self.protocol,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "nbench", "version": version()},
                    "instructions": INSTRUCTIONS + (MEASURING if self.jobs
                                                    else "")})
            if method == "ping":
                return result(ident, {})
            if method == "tools/list":
                return result(ident, {"tools": [describe(t)
                                                for t in self.tools]})
            if method == "tools/call":
                return result(ident, self.call(params.get("name"),
                                               params.get("arguments") or {}))
            return error(ident, -32601, f"no method {method!r}")
        except BadArguments as e:
            return error(ident, -32602, str(e))

    def call(self, name, arguments):
        if name not in self.tools:
            raise BadArguments(f"no tool {name!r}; there are "
                               + ", ".join(self.tools) + (
                                   "" if self.jobs or name not in JOB_TOOLS
                                   else " (measuring needs nbench mcp "
                                        "--allow-run)"))
        schema = describe(name)["inputSchema"]
        unknown = set(arguments) - set(schema["properties"])
        if unknown:
            raise BadArguments(f"{name} takes no {', '.join(sorted(unknown))}")
        missing = [p for p in schema["required"] if p not in arguments]
        if missing:
            raise BadArguments(f"{name} needs {', '.join(missing)}")
        try:
            if name in JOB_TOOLS:
                answer = getattr(self.jobs, name)(**arguments)
            else:
                answer = getattr(self.query(), name)(**arguments)
        except (QueryError, JobError) as e:
            return {"content": [{"type": "text", "text": str(e)}],
                    "isError": True}
        text = json.dumps(answer, ensure_ascii=False,
                          separators=(",", ":"))
        out = {"content": [{"type": "text", "text": text}], "isError": False}
        if self.protocol >= "2025-06-18":
            out["structuredContent"] = answer
        return out


class BadArguments(Exception):
    pass


def result(ident, value):
    return {"jsonrpc": "2.0", "id": ident, "result": value}


def error(ident, code, text):
    return {"jsonrpc": "2.0", "id": ident,
            "error": {"code": code, "message": text}}


def serve(directory, stdin=None, stdout=None, jobs=None):
    """Reads messages, a line each, until stdin closes. Anything else that
    would print goes to stderr: stdout carries only the protocol."""
    stdin = stdin or sys.stdin
    out = stdout or sys.stdout
    sys.stdout = sys.stderr
    server = Server(directory, jobs)
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as e:
            replies = [error(None, -32700, f"not JSON: {e}")]
        else:
            batch = message if isinstance(message, list) else [message]
            replies = [r for r in map(server.handle, batch) if r is not None]
            if isinstance(message, list) and replies:
                replies = [replies]
        for reply in replies:
            out.write(json.dumps(reply, ensure_ascii=False,
                                 separators=(",", ":")) + "\n")
            out.flush()
    return 0
