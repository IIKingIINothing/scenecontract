"""Read a delivered OpenUSD file for compare.py and snapshot.py. Needs Pixar's library (pxr).

Parts are rigid shapes on the stage's own timeline, with every reference loaded and default variants.
Blender brings the library along. Outside Blender it is the usd-core package.
"""
import bisect
import math
import re

ENDINGS = (".usd", ".usda", ".usdc", ".usdz")


class UsdDelivery:
    # A program with Y up axes may also store each part with Y up axes of its own. Both readings are
    # tried, and one of them has to fit the surfaces and the placements of the whole file.
    readings = (False, True)

    def __init__(self, path):
        try:
            from pxr import Tf, Usd, UsdGeom, UsdSkel
        except ImportError:
            raise ValueError("Reading USD files needs one package: pip install usd-core") from None
        self.geom, self.usd, self.skel = UsdGeom, Usd, UsdSkel
        try:
            self.stage = Usd.Stage.Open(str(path))
        except Tf.ErrorException as error:
            raise ValueError(f"USD could not open the file: {error}") from None
        if not self.stage or self.stage.GetCompositionErrors():
            raise ValueError("The USD file refers to something that could not be loaded")
        self.rate = self.stage.GetTimeCodesPerSecond()
        self.metres = UsdGeom.GetStageMetersPerUnit(self.stage)
        self.y_up = UsdGeom.GetStageUpAxis(self.stage) == "Y"
        self.first = Usd.TimeCode.EarliestTime()
        self.nodes, self.shapes, self.times, self.odd, self.groups, self.last = [], [], set(), {}, [], (None, None)
        found = {}
        for prim in self.stage.Traverse(Usd.TraverseInstanceProxies()):
            if not prim.IsA(UsdGeom.Xformable):
                continue
            if prim.IsA(UsdGeom.Xform) and self._blender_name(prim) is None:
                self.groups.append(prim)
            self.times.update(UsdGeom.Xformable(prim).GetTimeSamples())
            for prototype in (p for p in (prim, *self._above(prim)) if p.IsInstanceProxy()):
                self.times.update(UsdGeom.Xformable(prototype).GetTimeSamples() if
                                  prototype.IsA(UsdGeom.Xformable) else ())
            owner = self._owner(prim)
            if owner is None:
                continue
            if owner.GetPath() not in found:
                found[owner.GetPath()] = self._add(owner, self._blender_name(owner), [])
            if prim.IsA(UsdGeom.Gprim):
                i = found[owner.GetPath()]
                self.nodes[i]["mesh"] = i
                self.shapes[i].append(prim)
        self.times = [t / self.rate for t in sorted(self.times)]

    def _add(self, prim, name, shapes):
        self.nodes.append({"name": name, "prim": prim, **({"mesh": len(self.nodes)} if shapes else {})})
        self.shapes.append(shapes)
        return len(self.nodes) - 1

    @staticmethod
    def _above(prim):
        while (prim := prim.GetParent()) and not prim.IsPseudoRoot():
            yield prim

    @staticmethod
    def _blender_name(prim):
        for name in ("userProperties:blender:object_name", "userProperties:blenderName:object"):
            if (value := prim.GetAttribute(name)) and value.Get():
                return value.Get()
        return None

    def _owner(self, prim):
        """The part a prim belongs to: the object Blender named, or the shape itself."""
        if self._blender_name(prim):
            return prim
        if not prim.IsA(self.geom.Gprim):
            return None
        return next((p for p in self._above(prim) if self._blender_name(p)), prim)

    def find(self, name):
        """Match a part that Blender did not label, first by its exact name and then as 'Door_pull' for 'Door pull'.

        glTF converters put the shapes of a part in a group with the part's name. A shape carries the name
        of its mesh, which may be the name of another part, so groups go first.
        """
        wanted = re.sub(r"\W", "_", name)
        wanted = wanted if not wanted[:1].isdigit() else "_" + wanted
        for fits in (lambda p: (p.GetDisplayName() or p.GetName()) == name, lambda p: p.GetName() == wanted):
            found = [(g, own) for g in self.groups if fits(g) and (own := self._held(g))]
            if found:
                return [self._add(group, name, own) for group, own in found]
            shapes = [i for i, n in enumerate(self.nodes) if n["name"] is None and fits(n["prim"])]
            if shapes:
                return shapes
        return []

    def _held(self, group):
        """The shapes right inside a group. Shared shapes sit one level lower, in an instance that does not move."""
        inside = group.GetFilteredChildren(self.usd.TraverseInstanceProxies())
        for child in list(inside):
            if child.IsInstance() and not self.geom.Xformable(child).GetOrderedXformOps():
                inside += child.GetFilteredChildren(self.usd.TraverseInstanceProxies())
        return [p for p in inside if p.IsA(self.geom.Gprim)]

    @property
    def clips_in_file(self):
        return int(bool(self.times))

    def pick(self, clip):
        if clip not in (None, 1):
            raise ValueError("A USD file has one timeline, so there is no clip to choose")
        return (1, {"timeline": (self.times, None, None)}) if self.times else (None, {})

    def _drawn(self, i):
        """The shapes of a part that a viewer draws."""
        for prim in self.shapes[i]:
            image = self.geom.Imageable(prim)
            if image.ComputeVisibility(self.first) != "invisible" \
                    and image.ComputePurpose() not in ("guide", "proxy"):
                yield prim

    def unmeasured(self, i):
        owner = self.nodes[i]["prim"]
        for prim in self._drawn(i):
            chain = [prim, *self._above(prim)]
            if any(p.IsA(self.geom.PointInstancer) for p in chain):
                return "placed by an instancer, which is not measured"
            if any(self.geom.Imageable(p).GetVisibilityAttr().ValueMightBeTimeVarying()
                   for p in chain if p.IsA(self.geom.Imageable)):
                return "shown and hidden over time, which is not measured"
            binding = self.skel.BindingAPI(prim)
            if binding.GetBlendShapesAttr().HasAuthoredValue():
                return "reshaped by blend shapes, which are not measured"
            if binding.GetJointIndicesAttr().HasAuthoredValue():
                return "bent by a skeleton, which is not measured"
            if not prim.IsA(self.geom.Mesh):
                return f"stored as {prim.GetTypeName()}, which is not measured"
            mesh = self.geom.Mesh(prim)
            if mesh.GetPointsAttr().ValueMightBeTimeVarying() or \
                    mesh.GetFaceVertexIndicesAttr().ValueMightBeTimeVarying():
                return "reshaped over time, which is not measured"
            for p in chain[:chain.index(owner)]:
                space = self.geom.Xformable(p)
                if space.TransformMightBeTimeVarying() or space and space.GetResetXformStack():
                    return "made of shapes that move on their own, which is not measured"
            if mesh.GetSubdivisionSchemeAttr().Get() != "none":
                return "a surface that viewers smooth, which is not measured"
        try:
            self.surface(i)
        except ValueError:
            return "stored with faces that do not fit its points"
        return None

    def surface(self, i):
        """Points and faces of a part as a viewer draws them, in the part's own space."""
        if self.last[0] != i:
            self.last = i, self._surface(i)
        return self.last[1]

    def _surface(self, i):
        at = self.geom.XformCache(self.first)
        home, points, faces = at.GetLocalToWorldTransform(self.nodes[i]["prim"]).GetInverse(), [], []
        for prim in self._drawn(i):
            mesh = self.geom.Mesh(prim)
            here = mesh.GetPointsAttr().Get(self.first) or []
            corners = list(mesh.GetFaceVertexIndicesAttr().Get(self.first) or [])
            counts = list(mesh.GetFaceVertexCountsAttr().Get(self.first) or [])
            if sum(counts) != len(corners) or corners and not 0 <= min(corners) <= max(corners) < len(here):
                raise ValueError("Faces that do not fit the points")
            holes = set(mesh.GetHoleIndicesAttr().Get(self.first) or [])
            if prim != self.nodes[i]["prim"]:
                place = at.GetLocalToWorldTransform(prim) * home
                if any(abs(place[r][c] - (r == c)) > 1e-12 for r in range(4) for c in range(4)):
                    here = [place.Transform(p) for p in here]
            start, used = len(points), 0
            points.extend(here)
            for n, count in enumerate(counts):
                if count > 2 and n not in holes:
                    faces.append([start + c for c in corners[used:used + count]])
                used += count
        return points, faces

    def box(self, i):
        """Bounds of the faces a viewer would see, or None if there are none."""
        points, faces = self.surface(i)
        used = [points[k] for k in {c for face in faces for c in face}]
        if not used:
            return None
        if not all(math.isfinite(c) for p in used for c in p):
            return [[math.nan] * 3] * 2
        return [[float(pick(p[k] for p in used)) for k in range(3)] for pick in (min, max)]

    def above(self, i):
        return [p for p in self._above(self.nodes[i]["prim"]) if p.IsA(self.geom.Xformable)]

    def broken(self, _):
        """Parts placed by a value that is not a finite number, on their own or through a parent."""
        def bad(prim):
            if prim.GetPath() not in self.odd:
                space = self.geom.Xformable(prim)
                times = [self.usd.TimeCode.Default(), *space.GetTimeSamples()]
                self.odd[prim.GetPath()] = any(
                    not math.isfinite(c) for t in times for r in space.GetLocalTransformation(t) for c in r)
            return self.odd[prim.GetPath()]
        return lambda i: any(bad(p) for p in [self.nodes[i]["prim"], *self.above(i)]
                             if p.IsA(self.geom.Xformable))

    def worlds(self, _, time):
        """World matrices in metres with Z up, for a part's number or one of the prims above it."""
        # Converters round the time of a key to 32 bits. Reading a hair beside a key makes USD blend two
        # rotations, and its own rounding of a small 32 bit turn can move a distant part by centimetres.
        k = bisect.bisect_left(self.times, time)
        key = min(self.times[max(0, k - 1):k + 1], key=lambda t: abs(t - time), default=time)
        if abs(key - time) <= 2 ** -23 * abs(time):
            time = key
        at = self.geom.XformCache(self.usd.TimeCode(time * self.rate))

        def blender(i):
            m = at.GetLocalToWorldTransform(self.nodes[i]["prim"] if isinstance(i, int) else i)
            x, y, z = ([m[c][r] * self.metres for c in range(4)] for r in range(3))
            return [x, [-c for c in z], y] if self.y_up else [x, y, z]
        return blender
