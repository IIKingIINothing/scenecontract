"""Regenerate and verify both example reports in disposable directories."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent


def run(blender, folder):
    shutil.copytree(ROOT / "examples", folder / "examples",
                    ignore=shutil.ignore_patterns("*.blend*", "__pycache__"))
    prefix = [blender, "--background", "--factory-startup", "--disable-autoexec"]
    options = ["--python-exit-code", "2", "--python"]
    subprocess.run(prefix + options + [str(folder / "examples/cabinet.py")], check=True)
    for name, expected in (("limited", [True]*3+[False]*3), ("tracking", [True]*6)):
        result = folder / (name + ".json")
        scene = folder / "examples" / (name + ".blend")
        cmd = prefix + [str(scene)] + options + [str(ROOT / "sceneproof.py"), "--",
                str(ROOT / "examples/contract.json"), str(result)]
        proc = subprocess.run(cmd)
        if proc.returncode != (0 if all(expected) else 1):
            raise RuntimeError(f"Unexpected process exit {proc.returncode} for {name}")
        report = json.loads(result.read_text())
        rows = report["samples"]
        if [r["passed"] for r in rows] != expected or report["passed"] != all(expected):
            raise RuntimeError(f"Unexpected pass pattern for {name}")
        for row in rows:
            error = row["error_m"]["follower"]
            target = max(0, row["edit_m"] - .05) if name == "limited" else 0
            if abs(error - target) > 1e-6:
                raise RuntimeError(f"Wrong displacement for {name}")
        print(f"{name} verified. Last handle error {1000*error:.2f} mm", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--blender", default="blender", help="Path to the Blender executable")
    parser.add_argument("--output", type=Path, help="Keep examples and reports in a new folder")
    args = parser.parse_args()
    if args.output:
        args.output.mkdir(parents=True, exist_ok=False)
        run(args.blender, args.output.resolve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            run(args.blender, Path(tmp))
