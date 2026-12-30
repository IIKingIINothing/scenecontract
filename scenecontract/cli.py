"""Command line: python -m scenecontract SCENE.blend|FILE.glb CONTRACT.json --output REPORT_FOLDER"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

from . import __version__, delivery
from .contract import add_positions, normalize
from .report import write_html
from .scoring import INCONCLUSIVE, compare_rest, combine, score_behaviour, score_clip

EXIT = {"PASS": 0, "FAIL": 1, INCONCLUSIVE: 3}  # 2 means the check could not run


class CheckError(Exception):
    """The check could not be completed, so there is no verdict."""


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_blender(blender, scene, contract, folder, trust_scripts, timeout):
    token = secrets.token_hex(16)
    with tempfile.TemporaryDirectory(dir=folder, prefix="tmp_") as tmp:
        job, out = Path(tmp, "job.json"), Path(tmp, "measured.json")
        job.write_text(json.dumps({"token": token, "contract": contract}), encoding="utf8")
        command = [str(blender), "--background", "--factory-startup",
                   "--enable-autoexec" if trust_scripts else "--disable-autoexec", str(scene),
                   "--python-exit-code", "2", "--python",
                   str(Path(__file__).with_name("probe.py")), "--", str(job), str(out)]
        try:
            done = subprocess.run(command, capture_output=True, text=True, encoding="utf8",
                                  errors="replace", timeout=timeout)
        except FileNotFoundError:
            raise CheckError("Blender was not found. Use --blender with its full path") from None
        except subprocess.TimeoutExpired:
            raise CheckError(f"Blender did not finish within {timeout} seconds") from None
        if done.returncode or not out.exists():
            lines = [x.strip() for x in (done.stderr + "\n" + done.stdout).splitlines()
                     if re.match(r"\s*\w*(Error|Exception): ", x)]
            raise CheckError(lines[0] if lines else
                             f"Blender stopped with code {done.returncode} and no measurements")
        measured = json.loads(out.read_text(encoding="utf8"))
    if measured.get("token") != token:
        raise CheckError("The measurements do not belong to this run")
    return measured


def check(blender, scene, contract_path, folder, baseline=None, trust_scripts=False, timeout=300,
          positions=None):
    """Measure and score one scene. Returns the report dictionary."""
    scene, folder = Path(scene).resolve(), Path(folder)
    if not scene.is_file():
        raise CheckError(f"No scene file named {scene.name}")
    if scene.suffix.lower() not in (".blend", ".glb"):
        raise CheckError("Only .blend and .glb files can be checked")
    try:
        contract = normalize(json.loads(Path(contract_path).read_text(encoding="utf8")))
        if positions is not None:
            add_positions(contract, positions)
        approved = json.loads(Path(baseline).read_text(encoding="utf8")) if baseline else None
    except (OSError, ValueError) as error:
        raise CheckError(f"{type(error).__name__}: {error}") from None
    if approved is not None and "rest_pose_m" not in approved:
        raise CheckError("The baseline is not a SceneContract 2 report")
    if folder.exists():
        raise CheckError("The output folder already exists. Use a new one for every run")
    folder.mkdir(parents=True)
    before = digest(scene)
    if scene.suffix.lower() == ".glb":
        if approved or trust_scripts or positions:
            raise CheckError("--baseline, --positions and --trust-scripts apply to .blend scenes only")
        measured = delivery.measure(scene, contract["behaviours"])
        results = [score_clip(b, m["initial"], m["values"], m["poses"])
                   for b, m in zip(contract["behaviours"], measured, strict=True)]
        return {"tool": f"scenecontract {__version__}", "scene": scene.name, "scene_sha256": before,
                "verdict": combine(r["verdict"] for r in results), "blender": None,
                "warnings": [], "contract": contract, "behaviours": results,
                "changed_since_baseline": None}
    measured = run_blender(blender, scene, contract, folder.resolve(), trust_scripts, timeout)
    if digest(scene) != before:
        raise CheckError("The scene file changed during the check")
    scale = measured["unit_scale"]
    results = [score_behaviour(b, m["initial"], m["poses"], m["returned"], scale)
               for b, m in zip(contract["behaviours"], measured["behaviours"], strict=True)]
    rest, warnings = {}, []
    for m in measured["behaviours"]:
        rest.update(m["initial"])
    verdict = combine(r["verdict"] for r in results)
    changes = None
    if approved:
        tolerance = min(b["tolerance_m"] for b in contract["behaviours"])
        changes = compare_rest(approved["rest_pose_m"], rest, tolerance, scale)
        verdict = combine([verdict, *(c["verdict"] for c in changes.values())])
    if measured["scripts_blocked"]:
        verdict = INCONCLUSIVE
        warnings.append("This scene contains scripts or scripted drivers that were blocked, so the "
                        "measured motion may differ from what an artist sees. Review them, then "
                        "use --trust-scripts to let them run.")
    return {"tool": f"scenecontract {__version__}", "verdict": verdict, "scene": scene.name,
            "scene_sha256": before, "blender": measured["blender"], "unit_scale": scale,
            "scripts_trusted": trust_scripts, "warnings": warnings, "contract": contract,
            "behaviours": results, "changed_since_baseline": changes, "rest_pose_m": rest}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="scenecontract", description=(
        "Check that agreed parts follow or stay still when a control moves, in a Blender scene "
        "or in the clips of an exported .glb file."),
        epilog="Exit codes: 0 pass, 1 contract broken, 2 could not run, 3 inconclusive.")
    parser.add_argument("scene", type=Path)
    parser.add_argument("contract", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="A new folder for the report")
    parser.add_argument("--blender", default="blender", help="Path to the Blender executable")
    parser.add_argument("--baseline", type=Path, help="report.json of the approved revision")
    parser.add_argument("--trust-scripts", action="store_true",
                        help="Let scripts stored in the scene run. Review them first")
    parser.add_argument("--positions", type=int, metavar="N",
                        help="Also test N evenly spaced positions across each range")
    parser.add_argument("--timeout", type=float, default=300, help="Seconds to wait for Blender")
    args = parser.parse_args(argv)
    try:
        report = check(args.blender, args.scene, args.contract, args.output, args.baseline,
                       args.trust_scripts, args.timeout, args.positions)
        with (args.output / "report.json").open("x", encoding="utf8") as file:
            json.dump(report, file, indent=1, allow_nan=False)
        write_html(report, args.output / "report.html")
    except (CheckError, OSError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 2
    except Exception as error:  # Python would exit with 1, which means a broken contract here
        print(f"ERROR {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    print(report["verdict"], report["scene"])
    for item in report["behaviours"]:
        print(f"  {item['verdict']:<12} {item['name']}")
        for finding in item["findings"]:
            print(f"    {finding}")
    for name, change in (report["changed_since_baseline"] or {}).items():
        if change["verdict"] != "PASS":
            size = "missing from one report" if change["error_m"] is None else \
                f"{change['error_m'] * 1000:.2f} mm"
            print(f"  {change['verdict']:<12} {name} differs at rest from the baseline: {size}")
    for warning in report["warnings"]:
        print(f"  Note: {warning}")
    return EXIT[report["verdict"]]
