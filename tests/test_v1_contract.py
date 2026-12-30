import unittest
from scenecontract import score, validate

SPEC = dict(moving="door", follower="pull", stationary="side",
            axis="X", edits_m=[0, .25], tolerance_m=1e-5)
START = dict(moving=[2, 0, 0], follower=[1, 1, 0], stationary=[0, 0, 0])
MOVED = dict(moving=[2.25, 0, 0], follower=[1.25, 1, 0], stationary=[0, 0, 0])


class ContractTests(unittest.TestCase):
    def test_preserves_offset(self):
        self.assertTrue(score(SPEC, START, [START, MOVED])["passed"])

    def test_drift_on_another_axis(self):
        pose = dict(MOVED, follower=[1.25, 1, .1])
        self.assertFalse(score(SPEC, START, [START, pose])["passed"])

    def test_whole_assembly_moves(self):
        pose = dict(MOVED, stationary=[.25, 0, 0])
        self.assertFalse(score(SPEC, START, [START, pose])["passed"])

    def test_ignored_edit(self):
        self.assertFalse(score(SPEC, START, [START, START])["passed"])

    def test_exact_tolerance_fails(self):
        spec = dict(SPEC, tolerance_m=.125)
        pose = dict(MOVED, follower=[1.125, 1, 0])
        self.assertFalse(score(spec, START, [START, pose])["passed"])

    def test_negative_z(self):
        spec = dict(SPEC, axis="Z", edits_m=[0, -.25])
        pose = dict(MOVED, moving=[2, 0, -.25], follower=[1, 1, -.25])
        self.assertTrue(score(spec, START, [START, pose])["passed"])

    def test_interior_failure_despite_good_endpoints(self):
        spec = dict(SPEC, edits_m=[0, .125, .25])
        pose = dict(MOVED, moving=[2.125, 0, 0], follower=[1, 1, 0])
        report = score(spec, START, [START, pose, MOVED])
        self.assertEqual([r["passed"] for r in report["samples"]], [True, False, True])

    def test_missing_sample(self):
        with self.assertRaises(ValueError):
            score(SPEC, START, [START])

    def test_nan_in_observation(self):
        with self.assertRaises(ValueError):
            score(SPEC, START, [START, dict(MOVED, moving=[0, float('nan'), 0])])

    def test_invalid_contracts(self):
        for patch in [dict(axis="XY"), dict(follower="door"), dict(tolerance_m=-1),
                      dict(edits_m=[0, .1, .1]), dict(edits_m=[.1]),
                      dict(edits_m=[0, True]), dict(edits_m=[0, float('inf')]),
                      dict(tolerance_m=0), dict(unit="cm")]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate(dict(SPEC, **patch))
