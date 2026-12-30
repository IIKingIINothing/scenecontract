"""How far from the origin can a 0.01 mm check be trusted? Runs inside Blender.

Usage: blender --background --factory-startup --python experiments/precision.py -- NEW.csv SEED [SEED ...]
A correct parented pull is checked at growing distances and unit scales. Every error measured
here is rounding, so it should stay below the allowance used by scoring.py. Each row keeps the
worst case over all seeds.
"""
import csv
from pathlib import Path
import random
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]
from faults import empty_scene, parts  # noqa: E402
from scenecontract.probe import measure  # noqa: E402
from scenecontract.scoring import score_behaviour  # noqa: E402

out, *seeds = sys.argv[sys.argv.index("--") + 1:]
rows = []
for scale in (1.0, .01, .001):
    for distance in (0, 1, 10, 30, 100, 300, 1000, 3000, 10000):
        for edit, axis, limit in (("translate", "X", .5), ("rotate", "Z", 120)):
            cells, verdicts = [], []
            for seed in seeds:
                rng = random.Random(f"{seed} {scale} {distance} {edit}")
                empty_scene(scale)
                parts(scale, offset=distance + rng.random())
                b = {"name": "n", "control": "Panel", "edit": edit, "axis": axis,
                     "compare": "bounds", "follow": ["Pull"], "fixed": ["Side"],
                     "values": [0, *(rng.uniform(-limit, limit) for _ in range(40))],
                     "tolerance_m": 1e-5}
                m = measure(b, scale)
                r = score_behaviour(b, m["initial"], m["poses"], m["returned"], scale)
                cells += [o for s in r["samples"] for o in s["objects"].values()]
                verdicts.append(r["verdict"])
            rows.append({"unit_scale": scale, "distance_m": distance, "edit": edit,
                         "scenes": len(seeds), "measurements": len(cells),
                         "worst_error_mm": max(o["error_m"] for o in cells) * 1000,
                         "allowance_mm": max(o["noise_m"] for o in cells) * 1000,
                         "worst_share_of_allowance": max(o["error_m"] / o["noise_m"]
                                                         for o in cells),
                         "pass": verdicts.count("PASS"), "fail": verdicts.count("FAIL"),
                         "inconclusive": verdicts.count("INCONCLUSIVE")})
with open(out, "x", newline="") as file:
    writer = csv.DictWriter(file, rows[0])
    writer.writeheader()
    writer.writerows(rows)
