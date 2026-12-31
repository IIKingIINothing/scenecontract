"""Version 2 rules that need no Blender."""
import json
from pathlib import Path
import tempfile
import unittest

from scenecontract.contract import normalize
from scenecontract.report import write_html
from scenecontract.scoring import allowance, compare_rest, expected, float32_step, score_behaviour, verdict

DOOR = {"name": "Door", "control": "door", "edit": "rotate", "axis": "Z", "values": [0, 90],
        "follow": ["pull"], "fixed": ["frame"], "tolerance_m": 1e-4}


def contract(**changes):
    return {"schema": "scenecontract/2", "behaviours": [{**DOOR, **changes}]}


def pose(door, pull, frame=((0, 1, 0), (0, 2, 0))):
    return {"door": door, "pull": pull, "frame": frame}


START = pose([(0, 0, 0), (1, 0, 0)], [(1, 0, 0), (1, .1, 0)])
OPEN = pose([(0, 0, 0), (0, 1, 0)], [(0, 1, 0), (-.1, 1, 0)])


class ScoringTests(unittest.TestCase):
    def score(self, opened, returned=START, **changes):
        b = normalize(contract(**changes))["behaviours"][0]
        return score_behaviour(b, START, [START, opened], returned)

    def test_quarter_turns_about_each_axis(self):
        for axis, goal in (("X", (1, -3, 2)), ("Y", (3, 2, -1)), ("Z", (-2, 1, 3))):
            for got, want in zip(expected((1, 2, 3), "rotate", axis, 90, (0, 0, 0)), goal):
                self.assertAlmostEqual(got, want)

    def test_free_axis_agrees_with_letters_and_needs_no_unit_length(self):
        for letter, axis in (("X", [2, 0, 0]), ("Y", [0, .5, 0]), ("Z", [0, 0, 7])):
            for edit in ("translate", "rotate"):
                for a, b in zip(expected((1, 2, 3), edit, letter, .4, (3, 1, 2)),
                                expected((1, 2, 3), edit, axis, .4, (3, 1, 2))):
                    self.assertAlmostEqual(a, b)

    def test_turn_uses_the_hinge_line(self):
        for got, want in zip(expected((2, 0, 5), "rotate", "Z", 180 - 1e-9, (1, 0, 0)), (0, 0, 5)):
            self.assertAlmostEqual(got, want)

    def test_rigid_door_passes(self):
        self.assertEqual(self.score(OPEN)["verdict"], "PASS")

    def test_pull_that_moves_without_turning_fails(self):
        report = self.score({**OPEN, "pull": [(0, 1, 0), (0, 1.1, 0)]})
        self.assertEqual(report["verdict"], "FAIL")
        self.assertIn("direction, size or shape is wrong", report["findings"][0])
        self.assertIn("141.42 mm", report["findings"][0])

    def test_origin_mode_ignores_turning(self):
        opened = {**OPEN, "pull": [(0, 1, 0), (0, 1.1, 0)]}
        self.assertEqual(self.score(opened, compare="origin")["verdict"], "PASS")

    def test_failure_to_return_is_reported(self):
        report = self.score(OPEN, returned={**START, "pull": [(1, 0, .01), (1, .1, .01)]})
        self.assertEqual(report["verdict"], "FAIL")
        self.assertIn("after returning to the start", report["findings"][0])

    def test_close_calls_are_undecided(self):
        self.assertEqual(verdict(.5, .1, 1), "PASS")
        self.assertEqual(verdict(1.2, .1, 1), "FAIL")
        for error in (.95, 1, 1.05):
            self.assertEqual(verdict(error, .1, 1), "INCONCLUSIVE")

    def test_large_error_fails_even_when_noise_exceeds_tolerance(self):
        self.assertEqual(verdict(40, 3, 1), "FAIL")
        self.assertEqual(verdict(0, 3, 1), "INCONCLUSIVE")

    def test_far_parents_widen_the_allowance(self):
        def report(error, chains):
            b = normalize(contract())["behaviours"][0]
            opened = {**OPEN, "pull": [(x + error, y, z) for x, y, z in OPEN["pull"]]}
            return score_behaviour(b, START, [START, opened], START, chains=chains)
        far = {"pull": (1000.0, 1)}  # rounding there comes in steps of 0.06 mm
        self.assertEqual(report(3e-4, None)["verdict"], "FAIL")
        self.assertEqual(report(3e-4, far)["verdict"], "INCONCLUSIVE")
        self.assertEqual(report(3e-4, {"door": (1000.0, 1)})["samples"][1]["objects"]["pull"]["verdict"], "FAIL")
        self.assertEqual(report(.01, far)["verdict"], "FAIL")
        moved = {**START, "pull": [(x + 3e-4, y, z) for x, y, z in START["pull"]]}
        self.assertEqual(compare_rest(START, moved, 1e-4)["pull"]["verdict"], "FAIL")
        self.assertEqual(compare_rest(START, moved, 1e-4, chains=far)["pull"]["verdict"], "INCONCLUSIVE")

    def test_allowance_grows_with_distance_and_parents(self):
        self.assertEqual(allowance(1), 8 * 2 ** -23)
        self.assertEqual(allowance(2000, 3), 20 * 2 ** -13)

    def test_float32_step(self):
        self.assertEqual(float32_step(1), 2 ** -23)
        self.assertEqual(float32_step(2000), 2 ** -13)

    def test_bad_measurements_are_rejected(self):
        for opened in ({**OPEN, "pull": [(0, float("nan"), 0)] * 2}, {"door": OPEN["door"]},
                       {**OPEN, "pull": [(0, 1, 0)]}):
            with self.subTest(opened=opened), self.assertRaises(ValueError):
                self.score(opened)

    def test_baseline_finds_shift_and_missing_part(self):
        moved = {**START, "frame": [(0, 1, .005), (0, 2, .005)]}
        del moved["pull"]
        rows = compare_rest(START, moved, 1e-4)
        self.assertEqual({k: v["verdict"] for k, v in rows.items()},
                         {"door": "PASS", "pull": "INCONCLUSIVE", "frame": "FAIL"})


class ContractTests(unittest.TestCase):
    def test_version_1_contract_is_converted(self):
        path = Path(__file__).parents[1] / "examples/contract.json"
        b = normalize(json.loads(path.read_text()))["behaviours"][0]
        self.assertEqual((b["control"], b["follow"], b["fixed"], b["compare"]),
                         ("Slide", ["Pull"], ["Fixed"], "origin"))

    def test_invalid_contracts(self):
        for change in ({"axis": "x"}, {"edit": "scale"}, {"values": [1, 2]}, {"values": [0]},
                       {"values": [0, 180]}, {"values": [0, True]}, {"values": [0, 5, 5]},
                       {"follow": ["door"]}, {"follow": ["frame"]}, {"follow": [], "fixed": []},
                       {"tolerance_m": 0}, {"tolerance_mm": 1}, {"follow": "pull"}, {"name": " "},
                       {"compare": "pixels"}, {"axis": [0, 0, 0]}, {"axis": [1, 0]}, {"axis": [1, 0, True]},
                       {"clip": 0}, {"clip": True}, {"control": ["door"]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                normalize(contract(**change))

    def test_wrong_wrappers(self):
        for data in ([], {"schema": "scenecontract/3", "behaviours": [DOOR]},
                     {"schema": "scenecontract/2", "behaviours": []},
                     {"schema": "scenecontract/2", "behaviours": [DOOR, DOOR]}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                normalize(data)


class ReportTests(unittest.TestCase):
    def test_names_are_escaped(self):
        b = normalize(contract(name="<script>x</script>"))["behaviours"][0]
        report = {"scene": "a&b.blend", "verdict": "PASS", "warnings": [], "tool": "t",
                  "blender": "5", "scene_sha256": "0", "contract": {"behaviours": [b]},
                  "behaviours": [score_behaviour(b, START, [START, OPEN], START)],
                  "changed_since_baseline": None}
        with tempfile.TemporaryDirectory() as tmp:
            write_html(report, Path(tmp, "r.html"))
            page = Path(tmp, "r.html").read_text(encoding="utf8")
        self.assertNotIn("<script>", page)
        self.assertIn("a&amp;b.blend", page)


if __name__ == "__main__":
    unittest.main()
