"""Two runs compared: what changed past each metric's noise.

Numbers from different sessions compare only as well as the host holds
still between them; sizes and counts of deterministic programs compare
exactly, times do not. Same-session runs (nbench run, nbench ab) are how a
change is judged on a host that drifts."""

from .aggregate import worse_by
from .report.markdown import STATISTICS, Reading, fmt


def pairs(before, after, mapping=None):
    """(old variant, new variant) pairs: by mapping, else by name."""
    old, new = before["meta"]["variant_order"], after["meta"]["variant_order"]
    if mapping:
        return [(a, b) for a, b in mapping if a in old and b in new]
    common = [v for v in new if v in old]
    if common:
        return [(v, v) for v in common]
    if len(old) == 1 and len(new) == 1:
        return [(old[0], new[0])]
    return []


def changes(before, after, mapping=None, threshold=0.03):
    """[(suite, case, old, new, key, was, now, verdict)] where verdict is
    "worse", "better" or "changed" (no better direction)."""
    reading = Reading(after, threshold)
    found = []
    old_suites = {s["name"]: s for s in before["suites"]}
    for suite in after["suites"]:
        previous = old_suites.get(suite["name"])
        if not previous:
            continue
        primary = suite["primary"]
        for case, by_variant in suite["cases"].items():
            for a, b in pairs(before, after, mapping):
                was = previous["cases"].get(case, {}).get(a, {})
                now = by_variant.get(b, {})
                for key, value in now.items():
                    if (key in ("error", "reps") or key not in was or
                            STATISTICS.search(key) or
                            reading.metric(key, suite)["section"] == "run"):
                        continue
                    old_value = was[key]
                    m = reading.metric(key, suite)
                    if abs(value - old_value) <= (m["abs_tol"] or 0):
                        continue
                    noise = threshold if m["noise"] is None else m["noise"]
                    if key == primary:
                        noise = max(noise, was.get(key + "_noise", 0),
                                    now.get(key + "_noise", 0))
                    relative = abs(value - old_value) / max(abs(old_value),
                                                            1e-12)
                    if relative <= noise:
                        continue
                    verdict = ("changed" if not m["better"] else
                               "worse" if worse_by(value, old_value,
                                                   m["better"]) > 0
                               else "better")
                    found.append((suite["name"], case, a, b, key, old_value,
                                  value, verdict))
                if "error" in now and "error" not in was:
                    found.append((suite["name"], case, a, b, "error", "",
                                  now["error"], "worse"))
    return found


def render(found, limit=None):
    lines = []
    for suite, case, a, b, key, was, now, verdict in found[:limit]:
        names = a if a == b else f"{a} -> {b}"
        change = ""
        if isinstance(was, (int, float)) and was:
            change = f" ({(now - was) / abs(was):+.1%})"
        lines.append(f"  {verdict:7} {suite}/{case} [{names}] {key}: "
                     f"{fmt(was)} -> {fmt(now)}{change}")
    return lines


def parse_mapping(items):
    mapping = []
    for item in items or []:
        a, sep, b = item.partition("=")
        if not sep:
            raise SystemExit(f"nbench: --pair OLD=NEW, not {item!r}")
        mapping.append((a, b))
    return mapping


def sort(found):
    order = {"worse": 0, "better": 1, "changed": 2}

    def size(entry):
        was, now = entry[5], entry[6]
        if isinstance(was, (int, float)) and isinstance(now, (int, float)):
            return -abs(now - was) / max(abs(was), 1e-12)
        return 0

    return sorted(found, key=lambda e: (order[e[7]], size(e), e[0], e[1],
                                        e[4]))


def summary_line(found):
    worse = sum(1 for e in found if e[7] == "worse")
    better = sum(1 for e in found if e[7] == "better")
    return (f"{len(found)} metrics changed past their noise: {worse} worse, "
            f"{better} better, {len(found) - worse - better} other")

