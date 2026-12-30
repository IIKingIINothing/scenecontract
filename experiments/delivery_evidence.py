"""Check every exported sideboard with SceneContract and with the Khronos glTF validator.

Usage: python experiments/delivery_evidence.py EXPORT_FOLDER NEW_FOLDER [VALIDATOR]
"""
import csv
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scenecontract.cli import main  # noqa: E402

exports, out, *validator = sys.argv[1:]
out = Path(out)
out.mkdir(parents=True, exist_ok=False)
rows = []
for file in sorted(Path(exports).glob("*.glb")):
    main([str(file), str(ROOT / "examples/delivery_contract.json"), "--output", str(out / file.stem)])
    report = json.loads((out / file.stem / "report.json").read_text(encoding="utf8"))
    row = {"file": file.name}
    for b, r in zip(report["contract"]["behaviours"], report["behaviours"], strict=True):
        worst = max(s["objects"][n]["error_m"] for s in r["samples"] for n in b["follow"])
        row[b["name"]] = r["verdict"]
        row[f"{b['name']}, worst pull error mm"] = round(worst * 1000, 3)
    done = subprocess.run([validator[0] if validator else "gltf_validator", "-o", str(file)],
                          capture_output=True, text=True, encoding="utf8")
    found = json.loads(done.stdout)
    row.update(validator=found["validatorVersion"], validator_errors=found["issues"]["numErrors"],
               validator_warnings=found["issues"]["numWarnings"])
    rows.append(row)
with (out / "summary.csv").open("x", newline="") as f:
    writer = csv.DictWriter(f, rows[0])
    writer.writeheader()
    writer.writerows(rows)
