"""The .glb reader and clip scoring, on tiny files written here. No Blender needed."""
import contextlib
import io
import json
import math
from pathlib import Path
import struct
import tempfile
import unittest

from scenecontract.cli import main
from scenecontract.contract import add_positions, normalize
from scenecontract.delivery import Delivery, measure, read_glb
from scenecontract.scoring import score_clip

HALF = math.sqrt(.5)
TURN = [(0, 0, 0, 1), (0, HALF, 0, HALF)]  # a quarter turn about glTF's Y, which is Z up here
SLIDE = {"name": "Slide", "clip": "Open", "control": "Door", "edit": "translate", "axis": "X",
         "values": [0, 1], "follow": ["Pull"], "fixed": ["Frame"], "tolerance_m": 1e-4}
SWING = {**SLIDE, "name": "Swing", "edit": "rotate", "axis": "Z", "values": [0, 90]}


def write(path, tracks, parented=False, mode="LINEAR", clip="Open", kind=5126):
    """A door at the origin, a pull 1 m along X and a frame. tracks: (node, path, values)."""
    blob, views, accessors, samplers, channels = b"", [], [], [], []

    def add(rows, shape):
        nonlocal blob
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": 4 * len(rows) * len(rows[0])})
        blob += b"".join(struct.pack(f"<{len(r)}f", *r) for r in rows)
        accessors.append({"bufferView": len(views) - 1, "componentType": kind, "type": shape,
                          "count": len(rows)})
        return len(accessors) - 1
    box = {"componentType": 5126, "type": "VEC3", "count": 8, "min": [0, 0, 0], "max": [.2, .1, .1]}
    for node, target, values in tracks:
        samplers.append({"input": add([(i,) for i in range(len(values))], "SCALAR"),
                         "output": add(values, f"VEC{len(values[0])}"), "interpolation": mode})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": node, "path": target}})
    accessors.append(box)
    nodes = [{"name": "Door", "mesh": 0}, {"name": "Pull", "mesh": 0, "translation": [1, 0, 0]},
             {"name": "Frame", "translation": [0, 0, 3]}]
    if parented:
        nodes[0]["children"] = [1]
    doc = {"asset": {"version": "2.0"}, "nodes": nodes, "buffers": [{"byteLength": len(blob)}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": len(accessors) - 1}}]}],
           "bufferViews": views, "accessors": accessors,
           "animations": [{"name": clip, "samplers": samplers, "channels": channels}]}
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(struct.pack("<4sIIII", b"glTF", 2, 28 + len(text) + len(blob), len(text),
                                 0x4E4F534A) + text + struct.pack("<I4s", len(blob), b"BIN\0") + blob)


def rewrite(path, change):
    """Change the description inside a .glb file."""
    doc, blob = read_glb(path)
    change(doc)
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(struct.pack("<4sIIII", b"glTF", 2, 28 + len(text) + len(blob), len(text),
                                 0x4E4F534A) + text + struct.pack("<I4s", len(blob), b"BIN\0") + blob)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def score(self, behaviour, tracks, **options):
        write(self.tmp / "a.glb", tracks, **options)
        b = normalize({"schema": "scenecontract/2", "behaviours": [behaviour]})["behaviours"][0]
        m = measure(self.tmp / "a.glb", [b])[0]
        return score_clip(b, m["initial"], m["values"], m["poses"], m["chains"])

    def test_child_follows_slide_and_turn(self):
        self.assertEqual(self.score(SLIDE, [(0, "translation", [(0, 0, 0), (1, 0, 0)])],
                                    parented=True)["verdict"], "PASS")
        report = self.score(SWING, [(0, "rotation", TURN)], parented=True)
        self.assertEqual(report["verdict"], "PASS")
        self.assertAlmostEqual(report["samples"][-1]["value"], 90, 4)

    def test_far_parent_of_a_near_part(self):
        """A pull near the origin hangs under a node 1 km away, where steps are 0.06 mm."""
        for error, verdict in ((0, "INCONCLUSIVE"), (3e-4, "INCONCLUSIVE"), (.01, "FAIL")):
            write(self.tmp / "a.glb", [(0, "translation", [(0, 0, 0), (1, 0, 0)]),
                                       (1, "translation", [(-999, 0, 0), (-999 + error, 0, 0)])])

            def far(doc):
                doc["nodes"][0]["children"] = [3]
                doc["nodes"][1]["translation"] = [-999, 0, 0]
                doc["nodes"].append({"name": "Site", "translation": [1000, 0, 0], "children": [1]})
            rewrite(self.tmp / "a.glb", far)
            b = normalize({"schema": "scenecontract/2", "behaviours": [SLIDE]})["behaviours"][0]
            m = measure(self.tmp / "a.glb", [b])[0]
            self.assertEqual(m["chains"], {"Door": (0, 0), "Pull": (1001, 2), "Frame": (0, 0)})
            report = score_clip(b, m["initial"], m["values"], m["poses"], m["chains"])
            self.assertEqual(report["verdict"], verdict)

    def test_part_missing_from_the_clip(self):
        report = self.score(SLIDE, [(0, "translation", [(0, 0, 0), (1, 0, 0)])])
        self.assertIn("Pull did not stay with the control: up to 1000.00 mm", report["findings"][0])

    def test_drift_between_keyframes_is_measured(self):
        """Keys agree exactly, but a straight line replaces the arc: 1 - cos 45 degrees."""
        tracks = [(0, "rotation", TURN), (1, "translation", [(1, 0, 0), (0, 0, -1)]),
                  (1, "rotation", TURN)]
        report = self.score(SWING, tracks)
        self.assertEqual([s["verdict"] for s in report["samples"]], ["PASS", "FAIL", "PASS"])
        self.assertAlmostEqual(report["samples"][1]["objects"]["Pull"]["origin_error_m"],
                               1 - HALF, 5)

    def test_clip_that_stops_short(self):
        report = self.score(SLIDE, [(0, "translation", [(0, 0, 0), (.6, 0, 0)])], parented=True)
        self.assertEqual(report["verdict"], "FAIL")
        self.assertIn("never reaches 1000 mm: the closest it gets is 600.00 mm", report["findings"][0])

    def test_listed_position_between_samples_is_reached_and_measured(self):
        """200 mm in one move passes 105 mm, which is neither a keyframe nor a midpoint."""
        slide = [(0, "translation", [(0, 0, 0), (.2, 0, 0)])]
        good = self.score({**SLIDE, "values": [0, .105]}, slide, parented=True)
        self.assertEqual((good["verdict"], good["findings"]), ("PASS", []))
        self.assertTrue(any(abs(s["value"] - .105) < 1e-7 for s in good["samples"]))
        turn = self.score({**SWING, "values": [0, 37]}, [(0, "rotation", TURN)], parented=True)
        self.assertEqual(turn["verdict"], "PASS")
        self.assertTrue(any(abs(s["value"] - 37) < 1e-4 for s in turn["samples"]))

    def test_unnamed_clip_is_chosen_by_number(self):
        slide = [(0, "translation", [(0, 0, 0), (1, 0, 0)])]
        self.assertEqual(self.score({**SLIDE, "clip": 1}, slide, parented=True, clip=None)["verdict"], "PASS")
        with self.assertRaisesRegex(ValueError, "has 1 clip"):
            self.score({**SLIDE, "clip": 2}, slide, clip=None)

    def test_slanted_axis(self):
        """The hinge lies between X and Y. A part 1 m along X ends (-.5, .5, -r) away after 90 degrees."""
        axis = [HALF, HALF, 0]  # in Blender axes, so (HALF, 0, -HALF) in the file
        turn = [(0, 0, 0, 1), (.5, 0, -.5, HALF)]
        swing = {**SWING, "axis": axis}
        good = self.score(swing, [(0, "rotation", turn)], parented=True)
        self.assertEqual(good["verdict"], "PASS")
        self.assertAlmostEqual(good["samples"][-1]["value"], 90, 4)
        left = self.score(swing, [(0, "rotation", turn)])
        self.assertAlmostEqual(left["samples"][-1]["objects"]["Pull"]["origin_error_m"], 1, 5)

    def test_every_crossing_is_measured(self):
        """The clip opens and closes, so 0.3 is passed twice. The pull is wrong only on the way back."""
        tracks = [(0, "translation", [(0, 0, 0), (1, 0, 0), (0, 0, 0)]),
                  (1, "translation", [(1, 0, 0), (2, 0, 0), (1, .5, 0)])]
        report = self.score({**SLIDE, "values": [0, .3, 1]}, tracks)
        at = [s["verdict"] for s in report["samples"] if abs(s["value"] - .3) < 1e-6]
        self.assertEqual(at, ["PASS", "FAIL"])

    def test_position_beyond_the_move_is_still_missed(self):
        slide = [(0, "translation", [(0, 0, 0), (.2, 0, 0)])]
        report = self.score({**SLIDE, "values": [0, .205]}, slide, parented=True)
        self.assertIn("never reaches 205 mm", report["findings"][0])

    def test_step_clip_jumps_over_a_position(self):
        slide = [(0, "translation", [(0, 0, 0), (.2, 0, 0)])]
        report = self.score({**SLIDE, "values": [0, .105]}, slide, parented=True, mode="STEP")
        self.assertIn("never reaches 105 mm", report["findings"][0])

    def test_step_clip(self):
        report = self.score(SLIDE, [(0, "translation", [(0, 0, 0), (1, 0, 0)])], parented=True,
                            mode="STEP")
        self.assertEqual([round(s["value"], 6) for s in report["samples"]], [0, 0, 1])

    def test_step_clip_read_at_frame_times(self):
        times = [k / 30 for k in range(1, 181)]
        write(self.tmp / "a.glb", [(0, "translation", [(k, 0, 0) for k in range(180)])], mode="STEP")
        file = Delivery(self.tmp / "a.glb")
        (key, (_, values, mode)), = file.tracks("Open").items()
        stored = [struct.unpack("<f", struct.pack("<f", t))[0] for t in times]  # what a file holds
        got = [file.points(0, {key: (stored, values, mode)}, t)[0][0] for t in times]
        self.assertEqual([round(x) for x in got], list(range(180)))

    def test_unreadable_files_are_errors_not_verdicts(self):
        slide = [(0, "translation", [(0, 0, 0), (1, 0, 0)])]
        for options, message in (({"mode": "CUBICSPLINE"}, "Cubic"), ({"clip": "Shut"}, "one clip"),
                                 ({"kind": 5122}, "32 bit")):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, message):
                self.score(SLIDE, slide, **options)
        with self.assertRaisesRegex(ValueError, "clip field"):
            self.score({k: v for k, v in SLIDE.items() if k != "clip"}, slide)
        with self.assertRaisesRegex(ValueError, "named 'Knob'"):
            self.score({**SLIDE, "follow": ["Knob"]}, slide)

    def test_skinned_part_is_refused(self):
        path = self.tmp / 'a.glb'
        write(path, [(0, 'translation', [(0, 0, 0), (1, 0, 0)])])
        file = Delivery(path)
        file.nodes[1]['skin'] = 0
        with self.assertRaisesRegex(ValueError, 'skinned'):
            file.node('Pull')

    def test_command_line(self):
        contract = self.tmp / "c.json"
        contract.write_text(json.dumps({"schema": "scenecontract/2", "behaviours": [SLIDE]}))
        slide = [(0, "translation", [(0, 0, 0), (1, 0, 0)])]
        write(self.tmp / "good.glb", slide, parented=True)
        write(self.tmp / "bad.glb", slide)
        (self.tmp / "junk.glb").write_bytes(b"glTF")
        write(self.tmp / "text.gltf", slide)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            for name, code in (("good", 0), ("bad", 1), ("junk", 2)):
                out = self.tmp / name
                self.assertEqual(main([str(self.tmp / f"{name}.glb"), str(contract), "--output",
                                       str(out)]), code)
            self.assertEqual(main([str(self.tmp / "text.gltf"), str(contract), "--output",
                                   str(self.tmp / "text")]), 2)
        self.assertIn("read without Blender", (self.tmp / "bad/report.html").read_text("utf8"))


class PositionTests(unittest.TestCase):
    def test_even_positions_keep_the_listed_ones(self):
        contract = normalize({"schema": "scenecontract/2", "behaviours": [{**SLIDE, "values": [0, .3, 1]}]})
        self.assertEqual(add_positions(contract, 5)["behaviours"][0]["values"],
                         [0, .3, 1, .25, .5, .75])
        for bad in (1, 2.5, True):
            with self.assertRaises(ValueError):
                add_positions(contract, bad)


if __name__ == "__main__":
    unittest.main()
