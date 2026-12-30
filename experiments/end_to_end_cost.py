"""Whole run cost of more positions: start Blender, open the scene, check, score, write, exit.

Usage: python experiments/end_to_end_cost.py SCENE.blend CONTRACT.json NEW.csv [REPEATS] [BLENDER]
Uses the smallest and largest listed value of each behaviour as the range. The order rotates.
"""
import csv
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scenecontract.contract import normalize  # noqa: E402

COUNTS = (5, 41, 201)
scene, contract, out, *rest = sys.argv[1:]
repeats, blender = int(rest[0]) if rest else 5, rest[1] if len(rest) > 1 else "blender"
rows = []
with tempfile.TemporaryDirectory() as tmp:
    for count in COUNTS:
        data = normalize(json.loads(Path(contract).read_text()))
        for b in data["behaviours"]:
            far = max(b["values"], key=abs)
            b["values"] = [far * i / (count - 1) for i in range(count)]
        Path(tmp, f"{count}.json").write_text(json.dumps(data))
    for repeat in range(repeats + 1):  # the first round only warms the file cache
        for i in range(3):
            count = COUNTS[(repeat + i) % 3]
            start = time.perf_counter()
            done = subprocess.run([sys.executable, "-m", "scenecontract", str(Path(scene).resolve()),
                                   str(Path(tmp, f"{count}.json")), "--blender", blender, "--output",
                                   str(Path(tmp, f"{repeat}_{count}"))], cwd=ROOT, capture_output=True)
            seconds = time.perf_counter() - start
            if done.returncode:
                raise SystemExit(done.stdout.decode() + done.stderr.decode())
            if repeat:
                rows.append({"scene": Path(scene).stem, "behaviours": len(data["behaviours"]),
                             "repeat": repeat, "positions": count, "seconds": round(seconds, 4)})
with open(out, "x", newline="") as f:
    writer = csv.DictWriter(f, rows[0])
    writer.writeheader()
    writer.writerows(rows)
base = statistics.median(r["seconds"] for r in rows if r["positions"] == COUNTS[0])
for count in COUNTS:
    t = [r["seconds"] for r in rows if r["positions"] == count]
    m = statistics.median(t)
    print(f"{Path(scene).stem} {count:>3}: median {m:.3f} s ({min(t):.3f} to {max(t):.3f}), "
          f"added {1000 * (m - base):.0f} ms, {100 * (m / base - 1):+.1f} percent")
