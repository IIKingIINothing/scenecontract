"""What do more probes cost? Times 5, 41 and 201 even positions on the demonstration sideboard.

Usage: python experiments/probe_cost.py --blender BLENDER --scene revision_a.blend --output NEW.csv
Order is shuffled inside each repeat so that other load on the machine is shared fairly.
"""
import argparse
import csv
import json
from pathlib import Path
import random
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scenecontract.cli import check  # noqa: E402

COUNTS = (5, 41, 201)


def contract(count):
    data = json.loads((ROOT / "examples/sideboard_contract.json").read_text())
    for b in data["behaviours"]:
        end = b["values"][-1] if b["edit"] == "rotate" else -.35 if b["axis"] == "Y" else .7
        b["values"] = [end * i / (count - 1) for i in range(count)]
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blender", default="blender")
    parser.add_argument("--scene", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=12)
    args = parser.parse_args()
    rows, rng = [], random.Random(20261230)
    with tempfile.TemporaryDirectory() as tmp:
        for count in COUNTS:
            Path(tmp, f"{count}.json").write_text(json.dumps(contract(count)))
        for repeat in range(args.repeats + 1):
            for count in rng.sample(COUNTS, len(COUNTS)):
                start = time.perf_counter()
                report = check(args.blender, args.scene, Path(tmp, f"{count}.json"),
                               Path(tmp, f"out_{repeat}_{count}"))
                seconds = time.perf_counter() - start
                if report["verdict"] != "PASS":
                    raise SystemExit(f"Expected PASS, got {report['verdict']}")
                if repeat:  # the first round only warms the file cache
                    rows.append({"repeat": repeat, "positions_per_behaviour": count,
                                 "behaviours": 3, "seconds": round(seconds, 4)})
    with args.output.open("x", newline="") as file:
        writer = csv.DictWriter(file, rows[0])
        writer.writeheader()
        writer.writerows(rows)
    base = None
    for count in COUNTS:
        t = [r["seconds"] for r in rows if r["positions_per_behaviour"] == count]
        base = base or statistics.median(t)
        print(f"{count:>4} positions: median {statistics.median(t):.3f} s, range {min(t):.3f} to "
              f"{max(t):.3f}, {100 * (statistics.median(t) / base - 1):+.1f} percent")


if __name__ == "__main__":
    main()
