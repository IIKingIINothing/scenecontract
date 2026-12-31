"""Compare a delivered .glb or USD file with the Blender scene it came from. No contract needed.

For every visible part and sampled frame this asks: is it in the file, does it have the same shape,
and is it where the scene shows it? Placement and shape are measured apart, in metres.
"""
import math
from pathlib import Path
import statistics

from .delivery import Delivery
from .scoring import FAIL, INCONCLUSIVE, PASS, allowance, verdict
from .usd import ENDINGS, UsdDelivery


def _corners(box):
    (a, b, c), (d, e, f) = box
    return [(x, y, z) for x in (a, d) for y in (b, e) for z in (c, f)]


def _apply(m, p):
    return [m[r][0] * p[0] + m[r][1] * p[1] + m[r][2] * p[2] + m[r][3] for r in range(3)]


def _reading(matrix, box, turned):
    """A part whose own axes are Y up, described with Z up axes. The part itself stays the same."""
    if not turned:
        return matrix, box
    (a, b, c), (d, e, f) = box
    return [[r[0], -r[2], r[1], r[3]] for r in matrix], [[a, -f, b], [d, -c, e]]


def _size(box, matrix):
    points = [_apply(matrix, p) for p in _corners(box)]
    return max(math.dist(p, points[0]) for p in points)


def _unit_mistake(ratio, scale):
    """The unit mix-up that explains this size ratio, or 1. Other ratios count as shape errors."""
    mistakes = [1.0, 1 / scale, *(10.0 ** n for n in (-3, -2, -1, 1, 2, 3)),
                .0254, 1 / .0254, .3048, 1 / .3048]
    best = min(mistakes, key=lambda m: abs(ratio / m - 1))
    return best if abs(ratio / best - 1) < .02 else 1.0


def find_parts(file, wanted):
    """Which node of the file is each part, and the parts whose name fits more than one."""
    index, unclear = {}, set()
    for shaped in (False, True):  # a bone may share its name with a part, so parts with a mesh win
        found = [(n.get("name"), i) for i, n in enumerate(file.nodes) if ("mesh" in n) == shaped]
        names = [name for name, _ in found]
        index.update(found)
        unclear = {n for n in unclear if n not in names} | {n for n in names if names.count(n) > 1}
    for name in sorted(set(wanted) - index.keys()):
        if found := file.find(name):
            index[name] = found[0]
            unclear |= {name} if len(found) > 1 else set()
    return index, unclear


def compare(path, scene, tolerance=.001, clip=None):
    """Score a delivered file against a snapshot of its scene.

    A file with several clips is judged on its fullest one. If that fails, all clips are tried
    together, because some players run them so, and the finding says whether that would match.
    """
    file = (UsdDelivery if Path(path).suffix.lower() in ENDINGS else Delivery)(path)
    report = _compare(file, scene, tolerance, *file.pick(clip))
    if clip is None and report["clips_in_file"] > 1 and report["verdict"] == FAIL:
        together, clash = {}, False
        for n in range(1, report["clips_in_file"] + 1):
            tracks = file.tracks(n)
            clash |= bool(set(tracks) & set(together))
            together.update(tracks)
        if not clash:
            whole = _compare(file, scene, tolerance, "all", together)
            report["all_clips_together"] = {k: whole[k] for k in ("verdict", "findings", "parts")}
            lost = sum(r["problem"] == "out of place" for r in whole["parts"].values())
            report["findings"].insert(1 if report["size"] == 1 else 2, (
                "Played all together, the clips put every part in place" if not lost else
                f"Played all together, {lost} parts are still out of place"))
    return report


def _compare(file, scene, tolerance, clip, tracks):
    scale, frames = scene["unit_scale"], scene["frames"]
    parts = {n: p for n, p in scene["parts"].items() if any(p["boxes"])}
    index, unclear = find_parts(file, parts)
    rows = {n: {"verdict": PASS, "problem": None, "place_error_m": None,
                "place_noise_m": None, "shape_error_m": None, "frame": None} for n in parts}
    boxes, broken = {}, file.broken(tracks)
    for name, row in rows.items():
        node = file.nodes[index[name]] if name in index else None
        why = None if node is None or "mesh" not in node else file.unmeasured(index[name])
        box = None if node is None or why else file.box(index[name])
        if box is None and not why:
            row.update(verdict=FAIL, problem="missing" if node is None else "no shape")
        elif why:
            row.update(verdict=INCONCLUSIVE, problem=why)
        elif name in unclear:
            row.update(verdict=INCONCLUSIVE, problem="its name is used twice in the file")
        elif broken(index[name]) or parts[name].get("surface_gap", 0) is None \
                or not all(math.isfinite(c) for p in box for c in p):
            row.update(verdict=FAIL, problem="not numbers")
        else:
            boxes[name] = box
    keys = sorted({t for times, _, _ in tracks.values() for t in times})
    start = frames[0] / scene["fps"]
    shifts = {0.0, keys[0] - start} if keys else {0.0}
    checked = [n for n in boxes if parts[n]["boxes"][0]]
    size = 1.0
    if checked:
        at = file.worlds(tracks, start + (keys[0] - start if keys else 0))
        ratios = [_size(boxes[n], at(index[n])) / (_size(parts[n]["boxes"][0], parts[n]["matrices"][0]) * scale)
                  for n in checked if _size(parts[n]["boxes"][0], parts[n]["matrices"][0]) > 0]
        size = _unit_mistake(statistics.median(ratios), scale) if ratios else 1.0

    def rank(seen):
        """The most serious verdict first, then the largest error. Far frames carry more noise."""
        return (PASS, INCONCLUSIVE, FAIL).index(verdict(*seen[:2], tolerance)), seen[0]

    def shape_error(name, turned):
        part, box = parts[name], _reading([[0] * 4] * 3, boxes[name], turned)[1]
        shape = max(math.dist(_apply(m, a), _apply(m, b)) * scale
                    for m, here in zip(part["matrices"], part["boxes"]) if here
                    for a, b in zip(_corners(here), _corners(box)))
        # The gap between the two surfaces is in the part's own units, so apply its largest scale
        stretch = max(math.hypot(*(line[c] for line in part["matrices"][0])) for c in range(3))
        return max(shape, part.get("turned_gap" if turned else "surface_gap", 0) * stretch * scale)
    def measure(shift, turned):
        place = {n: (0.0, 0.0, frames[0]) for n in boxes}
        for k, frame in enumerate(frames):
            at = file.worlds(tracks, frame / scene["fps"] + shift)
            for name in boxes:
                part = parts[name]
                box = part["boxes"][k] or next(b for b in part["boxes"] if b)
                here, (there, _) = part["matrices"][k], _reading(at(index[name]), boxes[name], turned)
                error, above = 0, file.above(index[name])  # a far parent brings its rounding with it
                far = max((abs(line[3]) / size for up in above for line in at(up)), default=0)
                for p in [(0, 0, 0), *_corners(box)]:
                    a = [c * scale for c in _apply(here, p)]
                    b = [c / size for c in _apply(there, p)]
                    error, far = max(error, math.dist(a, b)), max(far, *map(abs, a))
                noise = allowance(far / scale, len(above)) * scale
                place[name] = max(place[name], (error, noise, frame), key=rank)
        return place
    tries = []
    for turned in file.readings:  # one reading for the whole file, so a part that was turned is still seen
        shapes = {n: shape_error(n, turned) for n in boxes}
        misfits = sum(s >= tolerance for s in shapes.values())
        for shift in sorted(shifts):
            place = measure(shift, turned)
            tries.append((misfits, sum(v[0] for v in place.values()), place, shapes, turned))
    _, _, best, shapes, turned = min(tries, key=lambda t: t[:2])
    for name, (error, noise, frame) in best.items():
        part, row, shape = parts[name], rows[name], shapes[name]
        late, late_frame, late_whole = part.get("turned_late_gap" if turned else "late_gap", (0, None, True))
        row.update(place_error_m=error, place_noise_m=noise, shape_error_m=shape, frame=frame,
                   verdict=verdict(error, noise, tolerance))
        if row["verdict"] == FAIL:
            row["problem"] = "out of place"
        elif shape >= tolerance:
            row.update(verdict=FAIL, problem="different shape")
        elif late >= tolerance:
            row.update(verdict=FAIL, problem="changes shape", shape_error_m=late, frame=late_frame)
        elif row["verdict"] == INCONCLUSIVE:
            row["problem"] = "too close to call at 32 bit precision"
        elif "surface_gap" not in part:
            row.update(verdict=INCONCLUSIVE, problem="its surface is stored in a form that is not read")
        elif not part.get("turned_whole" if turned else "surface_whole", True):
            row.update(verdict=INCONCLUSIVE, problem="its surface differs in too many places to search whole")
        elif not late_whole:
            row.update(verdict=INCONCLUSIVE, problem="its surface changes in too many places to search whole")
    moving = [n for n, p in parts.items() if any(
        max(math.dist(_apply(m, c), _apply(p["matrices"][0], c)) for c in _corners(next(filter(None, p["boxes"]))))
        * scale >= tolerance for m in p["matrices"][1:])]
    return {"parts": rows, "moving_parts": len(moving), "clip": clip, "size": size,
            "clips_in_file": file.clips_in_file,
            "findings": _findings(rows, len(moving), file.clips_in_file, size),
            "verdict": _overall(rows, size, scene)}


def _overall(rows, size, scene):
    found = {r["verdict"] for r in rows.values()}
    if FAIL in found or size != 1:
        return FAIL
    return INCONCLUSIVE if INCONCLUSIVE in found or not rows or scene["instanced_copies"] else PASS


def _names(names):
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _findings(rows, moving, clips, size):
    """Plain sentences, most serious first."""
    out = []
    if moving and not clips:
        out.append(f"The file has no animation. {moving} parts move in the scene")
    elif clips > 1:
        out.append(f"The animation is split into {clips} clips. The one with the most motion was checked")
    if size != 1:
        out.append(f"The file is {size:.4g} times its real size" if size > 1 else
                   f"The file is {1 / size:.4g} times smaller than its real size")
    groups = {}
    for name, row in rows.items():
        if row["problem"]:
            groups.setdefault(row["problem"], []).append(name)
    for problem, text in (("missing", "not in the file"), ("no shape", "in the file without any shape"),
                          ("not numbers", "stored with positions that are not numbers")):
        if problem in groups:
            out.append(f"{len(groups[problem])} of {len(rows)} parts are {text}: {_names(groups[problem])}")
    for problem, field in (("out of place", "place_error_m"), ("different shape", "shape_error_m")):
        if problem in groups:
            names = sorted(groups[problem], key=lambda n: -rows[n][field])
            text = "out of place" if problem == "out of place" else "in place with a different shape"
            when = f" at frame {rows[names[0]]['frame']}" if problem == "out of place" else ""
            out.append(f"{len(names)} of {len(rows)} parts are {text}. Worst: {names[0]}, "
                       f"{rows[names[0]][field] * 1000:.2f} mm{when}")
    if "changes shape" in groups:
        names = sorted(groups["changes shape"], key=lambda n: (rows[n]["frame"], -rows[n]["shape_error_m"]))
        out.append(f"{len(names)} of {len(rows)} parts change shape in the scene and stay rigid in the file. "
                   f"First seen: {names[0]}, {rows[names[0]]['shape_error_m'] * 1000:.2f} mm at frame "
                   f"{rows[names[0]]['frame']}")
    for problem, names in groups.items():
        if rows[names[0]]["verdict"] == INCONCLUSIVE:
            out.append(f"{len(names)} of {len(rows)} parts were not judged, {problem}: {_names(names)}")
    return out
