"""Cost of more positions in a scene that is already open. Runs inside Blender.

Usage: blender --background --factory-startup SCENE.blend --python experiments/warm_cost.py -- CONTRACT.json NEW.csv
"""
import csv
import json
from pathlib import Path
import statistics
import sys
from time import perf_counter

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
from scenecontract.contract import normalize  # noqa: E402
from scenecontract.probe import measure  # noqa: E402
from scenecontract.scoring import score_behaviour  # noqa: E402

contract, out = sys.argv[sys.argv.index("--") + 1:]
behaviours = normalize(json.loads(Path(contract).read_text()))["behaviours"]
scale, rows, counts = bpy.context.scene.unit_settings.scale_length, [], (5, 41, 201)
for repeat in range(11):
    for i in range(3):
        count = counts[(repeat + i) % 3]
        start = perf_counter()
        for b in behaviours:
            far = max(b["values"], key=abs)
            b = {**b, "values": [far * n / (count - 1) for n in range(count)]}
            m = measure(b, scale)
            assert score_behaviour(b, m["initial"], m["poses"], m["returned"], scale)["verdict"] == "PASS"
        if repeat:
            rows.append({"scene": Path(bpy.data.filepath).stem, "objects": len(bpy.context.scene.objects),
                         "repeat": repeat, "positions": count, "ms": round(1000 * (perf_counter() - start), 3)})
with open(out, "x", newline="") as f:
    writer = csv.DictWriter(f, rows[0])
    writer.writeheader()
    writer.writerows(rows)
for count in counts:
    print("@@ warm", rows[0]["scene"], count, statistics.median(r["ms"] for r in rows if r["positions"] == count), "ms")
