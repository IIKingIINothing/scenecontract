"""Turn measured points into verdicts. No Blender needed.

A pose maps each object name to world points in metres. Point 0 is the object's origin. The
others are the corners of its evaluated bounding box, so one distance in metres covers a part
that has moved, turned, been resized, or changed shape enough to alter its bounds.
"""
import math

PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"
NOISE_STEPS = 8  # allowance in float32 steps, measured by experiments/precision.py
LINK_STEPS = 4  # more for each parent above the part, measured by experiments/far_parents.py


def float32_step(size):
    """Gap between neighbouring 32 bit floats near this size. Blender stores transforms so."""
    size = abs(size)
    return 2.0 ** (math.frexp(size)[1] - 24) if size > 2.0 ** -126 else 2.0 ** -149


def allowance(size, links=0):
    """Rounding to expect in a position found through this many parents.

    `size` is the largest coordinate met on the way, not only where the part ends up: a part near
    the origin still carries the rounding of a parent that is far away.
    """
    return (NOISE_STEPS + LINK_STEPS * links) * float32_step(size)


def direction(axis):
    """A unit vector for X, Y, Z or a list of three numbers."""
    if isinstance(axis, str):
        return tuple(float(axis == letter) for letter in "XYZ")
    size = math.hypot(*axis)
    return tuple(c / size for c in axis)


def expected(point, edit, axis, value, pivot):
    """Where a point belongs after the edit, if it moves rigidly with the control."""
    u = direction(axis)
    if edit == "translate":
        return [p + value * d for p, d in zip(point, u)]
    c, s = math.cos(math.radians(value)), math.sin(math.radians(value))
    v = [p - q for p, q in zip(point, pivot)]
    along = sum(a * b for a, b in zip(u, v))
    cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    return [q + a * c + w * s + d * along * (1 - c) for q, a, w, d in zip(pivot, v, cross, u)]


def verdict(error, noise, tolerance):
    """A close call inside the rounding noise is reported as undecided."""
    if error - noise >= tolerance:
        return FAIL
    return PASS if error + noise < tolerance else INCONCLUSIVE


def combine(verdicts):
    verdicts = set(verdicts)
    return FAIL if FAIL in verdicts else INCONCLUSIVE if INCONCLUSIVE in verdicts else PASS


def _check(pose, names):
    if set(pose) != set(names):
        raise ValueError("A pose is missing an object or has an extra one")
    for name, points in pose.items():
        if not points or any(len(p) != 3 or not all(map(math.isfinite, p)) for p in points):
            raise ValueError(f"Invalid coordinates for {name!r}")


def _compare(goal, actual, tolerance, scale, origin_only, chain):
    if len(goal) != len(actual):
        raise ValueError("The number of measured points changed between poses")
    distances = [math.dist(g, a) for g, a in zip(goal, actual)]
    size = max(chain[0], *(abs(c) for p in [*goal, *actual] for c in p))
    noise = allowance(size / scale, chain[1]) * scale
    error = distances[0] if origin_only else max(distances)
    return {"error_m": error, "origin_error_m": distances[0], "noise_m": noise,
            "verdict": verdict(error, noise, tolerance)}


def score_behaviour(b, initial, poses, returned, scale=1.0, chains=None):
    """Score every requested edit, then the return to the starting pose.

    `chains` gives, for each object, the largest coordinate among its parents and how many it has.
    """
    chains = chains or {}
    names = [b["control"], *b["follow"], *b["fixed"]]
    if len(poses) != len(b["values"]):
        raise ValueError("Missing or unexpected samples")
    for pose in (initial, *poses, returned):
        _check(pose, names)
    pivot = initial[b["control"]][0]
    samples = []
    steps = [(v, p, False) for v, p in zip(b["values"], poses)] + [(0, returned, True)]
    for value, pose, back in steps:
        rows = {}
        for name in names:
            goal = initial[name] if name in b["fixed"] else [
                expected(p, b["edit"], b["axis"], value, pivot) for p in initial[name]]
            rows[name] = _compare(goal, pose[name], b["tolerance_m"], scale,
                                  b["compare"] == "origin", chains.get(name, (0, 0)))
        samples.append({"value": value, "return_to_start": back, "objects": rows,
                        "verdict": combine(r["verdict"] for r in rows.values())})
    tested = sorted(b["values"])
    return {"name": b["name"], "verdict": combine(s["verdict"] for s in samples),
            "largest_untested_gap": max(y - x for x, y in zip(tested, tested[1:])),
            "findings": _findings(b, names, samples), "samples": samples}


def score_clip(b, initial, values, poses, chains=None):
    """Score a delivered clip. Its own control motion supplies the edits."""
    chains = chains or {}
    names = [b["control"], *b["follow"], *b["fixed"]]
    pivot, samples = initial[b["control"]][0], []
    for pose in (initial, *poses):
        _check(pose, names)
    for value, pose in zip(values, poses, strict=True):
        rows = {}
        for name in names:
            goal = initial[name] if name in b["fixed"] else [
                expected(p, b["edit"], b["axis"], value, pivot) for p in initial[name]]
            rows[name] = _compare(goal, pose[name], b["tolerance_m"], 1.0, b["compare"] == "origin",
                                  chains.get(name, (0, 0)))
        samples.append({"value": value, "return_to_start": False, "objects": rows,
                        "verdict": combine(r["verdict"] for r in rows.values())})
    findings = _findings(b, names, samples)
    unit, factor = ("mm", 1000) if b["edit"] == "translate" else ("degrees", 1)
    reach = max(math.dist(p, pivot) for p in initial[b["control"]])
    for goal in {min(b["values"]), max(b["values"])} - {0}:
        near = min(values, key=lambda v: abs(v - goal))
        short = abs(near - goal) if b["edit"] == "translate" else reach * math.radians(abs(near - goal))
        if short >= b["tolerance_m"]:
            findings.append(f"{b['control']} never reaches {goal * factor:g} {unit}: the closest it "
                            f"gets is {near * factor:.2f} {unit}")
    tested = sorted(values)
    verdicts = [s["verdict"] for s in samples] + ([FAIL] if findings else [])
    return {"name": b["name"], "verdict": combine(verdicts), "findings": findings,
            "largest_untested_gap": max((y - x for x, y in zip(tested, tested[1:])), default=0),
            "samples": samples}


def _findings(b, names, samples):
    """One plain sentence for each object that broke the contract."""
    unit, factor = ("mm", 1000) if b["edit"] == "translate" else ("degrees", 1)
    out = []
    for name in names:
        bad = [s for s in samples if s["objects"][name]["verdict"] == FAIL]
        if not bad:
            continue
        worst = max(bad, key=lambda s: s["objects"][name]["error_m"])
        row = worst["objects"][name]
        if name == b["control"]:
            kind = "did not make the requested edit"
        elif name in b["fixed"]:
            kind = "should have stayed still"
        elif row["origin_error_m"] < b["tolerance_m"]:
            kind = "is in the right place, but its direction, size or shape is wrong"
        else:
            kind = "did not stay with the control"
        if all(s["return_to_start"] for s in bad):
            when = "after returning to the start"
        else:
            when = f"first failing sample {[s for s in bad if not s['return_to_start']][0]['value'] * factor:g} {unit}"
        out.append(f"{name} {kind}: up to {row['error_m'] * 1000:.2f} mm off, {when}")
    return out


def compare_rest(before, after, tolerance, scale=1.0, chains=None):
    """Compare two starting poses, to find parts that moved between revisions."""
    chains = chains or {}
    rows = {}
    for name in sorted(set(before) | set(after)):
        if name not in before or name not in after:
            rows[name] = {"verdict": INCONCLUSIVE, "error_m": None}
        else:
            r = _compare(before[name], after[name], tolerance, scale, False, chains.get(name, (0, 0)))
            rows[name] = {"verdict": r["verdict"], "error_m": r["error_m"]}
    return rows
