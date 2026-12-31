"""Command line: python -m scenecontract SCENE.blend|FILE.glb CONTRACT.json --output REPORT_FOLDER
or python -m scenecontract SCENE.blend EXPORT.glb --output REPORT_FOLDER to compare the two."""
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
from .compare import compare
from .contract import add_positions, normalize
from .report import write_comparison, write_html
from .scoring import INCONCLUSIVE, compare_rest, combine, score_behaviour, score_clip
from .usd import ENDINGS

EXIT = {"PASS": 0, "FAIL": 1, INCONCLUSIVE: 3}  # 2 means the check could not run


class CheckError(Exception):
    """The check could not be completed, so there is no verdict."""


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_blender(blender, scene, task, folder, trust_scripts, timeout, script="probe.py"):
    token = secrets.token_hex(16)
    with tempfile.TemporaryDirectory(dir=folder, prefix="tmp_") as tmp:
        job, out = Path(tmp, "job.json"), Path(tmp, "measured.json")
        job.write_text(json.dumps({"token": token, **task}), encoding="utf8")
        command = [str(blender), "--background", "--factory-startup",
                   "--enable-autoexec" if trust_scripts else "--disable-autoexec", str(scene),
                   "--python-exit-code", "2", "--python",
                   str(Path(__file__).with_name(script)), "--", str(job), str(out)]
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
        results = [score_clip(b, m["initial"], m["values"], m["poses"], m["chains"])
                   for b, m in zip(contract["behaviours"], measured, strict=True)]
        return {"tool": f"scenecontract {__version__}", "scene": scene.name, "scene_sha256": before,
                "verdict": combine(r["verdict"] for r in results), "blender": None,
                "warnings": [], "contract": contract, "behaviours": results,
                "changed_since_baseline": None}
    measured = run_blender(blender, scene, {"contract": contract}, folder.resolve(), trust_scripts, timeout)
    if digest(scene) != before:
        raise CheckError("The scene file changed during the check")
    scale = measured["unit_scale"]
    results = [score_behaviour(b, m["initial"], m["poses"], m["returned"], scale, m["chains"])
               for b, m in zip(contract["behaviours"], measured["behaviours"], strict=True)]
    rest, chains, warnings = {}, {}, []
    for m in measured["behaviours"]:
        rest.update(m["initial"])
        chains.update({n: max(c, chains.get(n, c)) for n, c in m["chains"].items()})
    verdict = combine(r["verdict"] for r in results)
    changes = None
    if approved:
        tolerance = min(b["tolerance_m"] for b in contract["behaviours"])
        changes = compare_rest(approved["rest_pose_m"], rest, tolerance, scale, chains)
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


def check_export(blender, scene, export, folder, tolerance=.001, clip=None, frames=60,
                 trust_scripts=False, timeout=300, ignore=()):
    """Compare a delivered .glb or USD file with the .blend it came from. Returns the report dictionary."""
    scene, export, folder = Path(scene).resolve(), Path(export).resolve(), Path(folder)
    for path, kinds in ((scene, (".blend",)), (export, (".glb", *ENDINGS))):
        if not path.is_file() or path.suffix.lower() not in kinds:
            raise CheckError(f"Expected a {' or '.join(kinds[:2])} file, got {path.name}")
    if folder.exists():
        raise CheckError("The output folder already exists. Use a new one for every run")
    if frames < 1 or not 0 < tolerance < float("inf"):
        raise CheckError("Frames and tolerance must be positive")
    folder.mkdir(parents=True)
    before = digest(scene)
    task = {"frames": frames, "export": str(export), "tolerance": tolerance}
    seen = run_blender(blender, scene, task, folder.resolve(), trust_scripts, timeout, "snapshot.py")
    if digest(scene) != before:
        raise CheckError("The scene file changed during the check")
    unknown = [name for name in ignore if name not in seen["parts"]]
    if unknown:
        raise CheckError(f"Nothing visible in the scene is named {unknown[0]!r}")
    for name in ignore:
        del seen["parts"][name]
    result, warnings = compare(export, seen, tolerance, clip), []
    if ignore:
        warnings.append(f"Left out on request: {', '.join(ignore)}.")
    if seen["instanced_copies"]:
        warnings.append(f"{seen['instanced_copies']} instanced copies in the scene were not checked.")
    if seen["unbaked_physics"]:
        warnings.append("This scene's rigid body physics is not baked. Blender can work it out differently "
                        "each time, so parts may be out of place in one check and in place in the next. "
                        "Bake it, save the scene and export again.")
    if seen["scripts_blocked"]:
        result["verdict"] = INCONCLUSIVE
        warnings.append("This scene contains scripts that were blocked, so its motion may be wrong "
                        "here. Review them, then use --trust-scripts.")
    return {"tool": f"scenecontract {__version__}", "scene": scene.name, "scene_sha256": before,
            "export": export.name, "export_sha256": digest(export), "blender": seen["blender"],
            "unit_scale": seen["unit_scale"], "frames": seen["frames"], "tolerance_m": tolerance,
            "scripts_trusted": trust_scripts, "warnings": warnings, **result}


def finish(report, folder, write):
    with (folder / "report.json").open("x", encoding="utf8") as file:
        json.dump(report, file, indent=1, allow_nan=False)
    write(report, folder / "report.html")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="scenecontract", description=(
        "Check that agreed parts follow or stay still when a control moves, in a Blender scene "
        "or in the clips of an exported .glb file."),
        epilog="Exit codes: 0 pass, 1 contract broken, 2 could not run, 3 inconclusive.")
    parser.add_argument("scene", type=Path)
    parser.add_argument("contract", type=Path, help="A contract, or the .glb or USD file exported from the scene")
    parser.add_argument("--output", type=Path, required=True, help="A new folder for the report")
    parser.add_argument("--blender", default="blender", help="Path to the Blender executable")
    parser.add_argument("--baseline", type=Path, help="report.json of the approved revision")
    parser.add_argument("--trust-scripts", action="store_true",
                        help="Let scripts stored in the scene run. Review them first")
    parser.add_argument("--positions", type=int, metavar="N",
                        help="Also test N evenly spaced positions across each range")
    parser.add_argument("--tolerance", type=float, metavar="METRES",
                        help="Allowed error when comparing an export. Default 0.001")
    parser.add_argument("--clip", help="Clip name or number to compare. Default: the fullest one")
    parser.add_argument("--ignore", action="append", default=[], metavar="PART",
                        help="Leave a part out when comparing. Repeat for more. The report says so")
    parser.add_argument("--timeout", type=float, default=300, help="Seconds to wait for Blender")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # part names can hold any character
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        if args.contract.suffix.lower() in (".glb", *ENDINGS):
            if args.baseline or args.positions:
                raise CheckError("--baseline and --positions need a contract")
            clip = int(args.clip) if (args.clip or "").isdigit() else args.clip
            report = check_export(args.blender, args.scene, args.contract, args.output,
                                  .001 if args.tolerance is None else args.tolerance, clip,
                                  trust_scripts=args.trust_scripts, timeout=args.timeout,
                                  ignore=args.ignore)
            finish(report, args.output, write_comparison)
            print(report["verdict"], report["export"], "against", report["scene"])
            passed = sum(r["verdict"] == "PASS" for r in report["parts"].values())
            print(f"  {passed} of {len(report['parts'])} parts match")
            for line in report["findings"] + [f"Note: {w}" for w in report["warnings"]]:
                print(f"  {line}")
            return EXIT[report["verdict"]]
        if args.tolerance is not None or args.clip or args.ignore:
            raise CheckError("--tolerance, --clip and --ignore are for comparing an export. A contract has its own")
        report = check(args.blender, args.scene, args.contract, args.output, args.baseline,
                       args.trust_scripts, args.timeout, args.positions)
        finish(report, args.output, write_html)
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
