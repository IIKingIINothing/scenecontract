"""Run the original prototype and version 2 on the same designed scenes.

Usage: python experiments/compare_versions.py --blender BLENDER --output NEW_FOLDER
Version 1 gets the closest contract it can express: one control, one follower, one fixed part.
"""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scenecontract.cli import CheckError, check  # noqa: E402

WORD = {0: "PASS", 1: "FAIL"}


def version_1(blender, scene, b, folder):
    if b["edit"] != "translate":
        return "CANNOT EXPRESS"
    contract, report = folder / "v1_contract.json", folder / "v1_report.json"
    contract.write_text(json.dumps({"moving": b["control"], "follower": b["follow"][0],
                                    "stationary": b["fixed"][0], "axis": b["axis"],
                                    "tolerance_m": b["tolerance_m"], "edits_m": b["values"]}))
    done = subprocess.run([blender, "--background", "--factory-startup", "--disable-autoexec",
                           str(scene), "--python-exit-code", "2", "--python",
                           str(ROOT / "original_v1/sceneproof_v1.py"), "--", str(contract),
                           str(report)], capture_output=True, timeout=300)
    return WORD[done.returncode] if report.exists() else "ERROR"


def judge(verdict, broken):
    if verdict in ("ERROR", "CANNOT EXPRESS", "INCONCLUSIVE"):
        return "no verdict"
    if verdict == "FAIL":
        return "correct" if broken else "false alarm"
    return "missed" if broken else "correct"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blender", default="blender")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    subprocess.run([args.blender, "--background", "--factory-startup", "--python-exit-code", "2",
                    "--python", str(ROOT / "examples/faults.py"), "--", str(out / "scenes")],
                   check=True, capture_output=True)
    rows = []
    for case in json.loads((out / "scenes/cases.json").read_text()):
        folder = out / case["name"]
        folder.mkdir()
        scene = out / "scenes" / f"{case['name']}.blend"
        contract = folder / "contract.json"
        contract.write_text(json.dumps(case["contract"], indent=1))
        old = version_1(args.blender, scene, case["contract"]["behaviours"][0], folder)

        def run(tag, **options):
            try:
                report = check(args.blender, scene, contract, folder / tag, **options)
            except CheckError as error:
                return "ERROR", str(error)
            (folder / tag / "report.json").write_text(json.dumps(report))
            return report["verdict"], "; ".join(report["behaviours"][0]["findings"])

        new, finding = run("v2")
        extra = ""
        if "trust" in case["note"]:
            extra, finding = run("v2_trusted", trust_scripts=True)
        if "baseline" in case["note"]:
            extra, _ = run("v2_baseline", baseline=out / "slide_good/v2/report.json")
        rows.append({"scene": case["name"], "broken_by_design": case["broken"], "v1": old,
                     "v1_result": judge(old, case["broken"]), "v2": new,
                     "v2_result": judge(new, case["broken"]), "v2_with_option": extra,
                     "design": case["reason"], "note": case["note"], "v2_finding": finding})
        print(f"{case['name']:<26} broken={case['broken']!s:<6} v1={old:<15} v2={new:<13} {extra}")
    with (out / "comparison.csv").open("w", newline="", encoding="utf8") as file:
        writer = csv.DictWriter(file, rows[0])
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
