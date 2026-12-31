"""Measure the clips inside a delivered .glb file. Needs neither Blender nor any package.

The file is read directly, so no importer can hide or add a fault. Positions are converted from
glTF's Y up axes to the Z up axes used in contracts. Parts are measured at every keyframe and
halfway between keyframes, because players interpolate there, and wherever the control passes a
position listed in the contract.
"""
from bisect import bisect_left
import json
import math
from pathlib import Path
import struct

from .scoring import direction

WIDTH = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}
REST = {"translation": (0, 0, 0), "rotation": (0, 0, 0, 1), "scale": (1, 1, 1)}


def read_glb(path):
    data = Path(path).read_bytes()
    if len(data) < 20 or data[:4] != b"glTF" or struct.unpack_from("<I", data, 4)[0] != 2:
        raise ValueError("Not a glTF 2.0 binary file")
    chunks, at = {}, 12
    while at + 8 <= len(data):
        size, kind = struct.unpack_from("<I4s", data, at)
        chunks.setdefault(kind, data[at + 8:at + 8 + size])
        at += 8 + size
    return json.loads(chunks[b"JSON"]), chunks.get(b"BIN\0", b"")


def _floats(doc, blob, index):
    acc = doc["accessors"][index]
    if acc["componentType"] != 5126 or "sparse" in acc or "bufferView" not in acc:
        raise ValueError("Animation data must be plain 32 bit floats")
    view = doc["bufferViews"][acc["bufferView"]]
    if view.get("extensions") or view["buffer"] != 0 or "uri" in doc["buffers"][0]:
        raise ValueError("Compressed or external animation data is not supported")
    n = WIDTH[acc["type"]]
    step = view.get("byteStride", 4 * n)
    start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    return [struct.unpack_from(f"<{n}f", blob, start + i * step) for i in range(acc["count"])]


def _matrix(t, q, s):
    size = math.sqrt(sum(c * c for c in q))
    x, y, z, w = (c / size for c in q)
    r = ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
         (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
         (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))
    return [[r[i][k] * s[k] for k in range(3)] + [t[i]] for i in range(3)]


def _join(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) + (a[i][3] if j == 3 else 0)
             for j in range(4)] for i in range(3)]


def _slerp(a, b, u):
    dot = sum(x * y for x, y in zip(a, b))
    if dot < 0:
        b, dot = [-x for x in b], -dot
    if dot > .999999:
        return [x + (y - x) * u for x, y in zip(a, b)]
    angle = math.acos(dot)
    p, q = math.sin((1 - u) * angle) / math.sin(angle), math.sin(u * angle) / math.sin(angle)
    return [p * x + q * y for x, y in zip(a, b)]


class Delivery:
    def __init__(self, path):
        self.doc, self.blob = read_glb(path)
        self.nodes = self.doc.get("nodes", [])
        self.parent = {c: i for i, n in enumerate(self.nodes) for c in n.get("children", [])}
        self.clips = {}
        for clip in self.doc.get("animations", []):
            self.clips.setdefault(clip.get("name"), []).append(clip)

    readings = (False,)  # worlds() and box() already turn every part to Z up

    @property
    def clips_in_file(self):
        return len(self.doc.get("animations", []))

    def find(self, _):
        return []

    def pick(self, clip):
        """The clip to compare and its tracks. Default: the one that moves most."""
        if clip is None and self.clips_in_file:
            clip = max(range(1, self.clips_in_file + 1),
                       key=lambda n: len(self.doc["animations"][n - 1]["channels"]))
        return clip, {} if clip is None else self.tracks(clip)

    def unmeasured(self, i):
        if "skin" in self.nodes[i]:
            return "bent by a skeleton, which is not measured"
        if any("targets" in p for p in self.doc["meshes"][self.nodes[i]["mesh"]]["primitives"]):
            return "reshaped by morph targets, which are not measured"
        return None

    def broken(self, tracks):
        """Nodes placed by a value that is not a finite number, on their own or through a parent."""
        own = {i for (i, _), (times, values, _) in tracks.items()
               if not all(map(math.isfinite, (*times, *(c for v in values for c in v))))}

        def bad(i):
            placed = [c for k in ("translation", "rotation", "scale", "matrix") for c in self.nodes[i].get(k, ())]
            return i in own or not all(map(math.isfinite, placed)) or i in self.parent and bad(self.parent[i])
        return bad

    def above(self, i):
        found = []
        while i in self.parent:
            i = self.parent[i]
            found.append(i)
        return found

    def worlds(self, tracks, time):
        """World matrices of the parts, turned from glTF's axes to Blender's on both sides."""
        known = {}

        def world(i):
            if i not in known:
                local = self._local(i, tracks, time)
                known[i] = _join(world(self.parent[i]), local) if i in self.parent else local
            return known[i]

        def blender(i):
            x, y, z = world(i)
            return [[r[0], -r[2], r[1], r[3]] for r in (x, [-c for c in z], y)]
        return blender

    def box(self, i):
        """The part's bounds in its own Blender axes, or None if it has no faces."""
        mesh = self.nodes[i].get("mesh")
        faces = [p for p in self.doc["meshes"][mesh]["primitives"] if p.get("mode", 4) >= 4] \
            if mesh is not None else []
        if not faces:
            return None
        boxes = [self.doc["accessors"][p["attributes"]["POSITION"]] for p in faces]
        low = [min(b["min"][k] for b in boxes) for k in range(3)]
        high = [max(b["max"][k] for b in boxes) for k in range(3)]
        return [[low[0], -high[2], low[1]], [high[0], -low[2], high[1]]]

    def node(self, name):
        found = [i for i, n in enumerate(self.nodes) if n.get("name") == name]
        if len(found) != 1:
            raise ValueError(f"Expected one part named {name!r} in the file, found {len(found)}")
        if "skin" in self.nodes[found[0]]:
            raise ValueError(f"{name!r} is a skinned mesh, which is not supported")
        return found[0]

    def tracks(self, clip):
        found = self.clips.get(clip, [])
        if isinstance(clip, int):
            count = len(self.doc.get("animations", []))
            if clip > count:
                raise ValueError(f"No clip number {clip}: the file has {count} clip{'s' * (count != 1)}")
            found = [self.doc["animations"][clip - 1]]
        if len(found) != 1:
            raise ValueError(f"Expected one clip named {clip!r}, found {len(found)}. "
                             f"The file has {sorted(map(str, self.clips))}")
        tracks = {}
        for ch in found[0]["channels"]:
            path, node = ch["target"]["path"], ch["target"].get("node")
            if path not in REST or node is None:
                continue
            sampler = found[0]["samplers"][ch["sampler"]]
            mode = sampler.get("interpolation", "LINEAR")
            if mode == "CUBICSPLINE":
                raise ValueError("Cubic spline clips are not supported yet. Export sampled clips")
            times = [t[0] for t in _floats(self.doc, self.blob, sampler["input"])]
            tracks[node, path] = times, _floats(self.doc, self.blob, sampler["output"]), mode
        return tracks

    def _local(self, i, tracks, time):
        node = self.nodes[i]
        if "matrix" in node:
            m = node["matrix"]
            return [[m[c * 4 + r] for c in range(4)] for r in range(3)]
        out = {}
        for path, rest in REST.items():
            out[path] = node.get(path, rest)
            if time is None or (i, path) not in tracks:
                continue
            times, values, mode = tracks[i, path]
            after = min(bisect_left(times, time), len(times) - 1)
            # Files store times as 32 bit floats, so a frame can seem to fall just before its own key
            if times[after] - time <= 1e-6 * max(1, times[after]) or after == 0:
                out[path] = values[after]
            elif mode == "STEP":
                out[path] = values[after - 1]
            else:
                a, b = values[after - 1], values[after]
                u = (time - times[after - 1]) / (times[after] - times[after - 1])
                out[path] = _slerp(a, b, u) if path == "rotation" else \
                    [x + (y - x) * u for x, y in zip(a, b)]
        return _matrix(out["translation"], out["rotation"], out["scale"])

    def corners(self, i):
        mesh = self.nodes[i].get("mesh")
        if mesh is None:
            return [(.1, 0, 0), (0, .1, 0), (0, 0, .1)]
        boxes = [self.doc["accessors"][p["attributes"]["POSITION"]]
                 for p in self.doc["meshes"][mesh]["primitives"]]
        low = [min(b["min"][k] for b in boxes) for k in range(3)]
        high = [max(b["max"][k] for b in boxes) for k in range(3)]
        return [(x, y, z) for x in (low[0], high[0]) for y in (low[1], high[1])
                for z in (low[2], high[2])]

    def chain(self, i, tracks=None, time=None):
        """The largest coordinate among a part's parents, and how many parents it has."""
        far, links, up = 0.0, 0, i
        while up in self.parent:
            up, links = self.parent[up], links + 1
            far = max(far, *map(abs, self.points(up, tracks, time)[0]))
        return far, links

    def points(self, i, tracks=None, time=None):
        world, up = self._local(i, tracks or {}, time), i
        while up in self.parent:
            up = self.parent[up]
            world = _join(self._local(up, tracks or {}, time), world)
        out = []
        for p in [(0, 0, 0), *self.corners(i)]:
            x, y, z = (sum(world[r][k] * p[k] for k in range(3)) + world[r][3] for r in range(3))
            out.append((x, -z, y))
        return out


def _progress(b, before, after):
    """How far the control has moved or turned, judged from its own measured points."""
    axis = direction(b["axis"])
    if b["edit"] == "translate":
        return sum((x - y) * d for x, y, d in zip(after[0], before[0], axis))

    def arm(points, n):
        """The part of an arm from the control's origin that is square to the axis."""
        v = [x - y for x, y in zip(points[n], points[0])]
        along = sum(a * d for a, d in zip(v, axis))
        return [a - along * d for a, d in zip(v, axis)]
    far = max(range(len(before)), key=lambda n: math.hypot(*arm(before, n)))
    u, v = arm(before, far), arm(after, far)
    cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    return math.degrees(math.atan2(sum(c * d for c, d in zip(cross, axis)),
                                   sum(a * c for a, c in zip(u, v))))


def _crossings(progress, times, goal):
    """Times between samples at which a moving control passes a listed position."""
    found = []
    for a, b in zip(times, times[1:]):
        low, high = progress(a) - goal, progress(b) - goal
        if low * high >= 0:
            continue
        for _ in range(60):
            middle = (a + b) / 2
            if (progress(middle) - goal) * low > 0:
                a = middle
            else:
                b = middle
        if abs(progress(b) - goal) < 1e-6:  # a stepped clip jumps past without being there
            found.append(b)
    return found


def measure(path, behaviours):
    """Return, for each behaviour, the rest pose, the edits found in its clip and the poses."""
    file, result = Delivery(path), []
    for b in behaviours:
        if not b.get("clip"):
            raise ValueError(f"{b['name']}: name the clip to check with a clip field")
        nodes = {n: file.node(n) for n in [b["control"], *b["follow"], *b["fixed"]]}
        tracks = file.tracks(b["clip"])
        keys = sorted({t for times, _, _ in tracks.values() for t in times})
        if not keys:
            raise ValueError(f"{b['name']}: clip {b['clip']!r} moves nothing")
        times = sorted({*keys, *((a + c) / 2 for a, c in zip(keys, keys[1:]))})
        initial = {n: file.points(i) for n, i in nodes.items()}

        def progress(time):
            control = b["control"]
            return _progress(b, initial[control], file.points(nodes[control], tracks, time))
        times = sorted({*times, *(t for v in b["values"] for t in _crossings(progress, times, v))})
        poses = [{n: file.points(i, tracks, t) for n, i in nodes.items()} for t in times]
        values = [_progress(b, initial[b["control"]], p[b["control"]]) for p in poses]
        chains = {n: max(file.chain(i, tracks, t) for t in (None, *times)) for n, i in nodes.items()}
        result.append({"initial": initial, "values": values, "poses": poses, "chains": chains})
    return result
