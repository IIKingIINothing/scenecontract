"""Check rigid translations in a Blender scene. Pure scoring works without Blender."""

import json
import math
import sys
from pathlib import Path

ROLES = ("moving", "follower", "stationary")


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate(contract):
    expected = {*ROLES, "axis", "tolerance_m", "edits_m"}
    if not isinstance(contract, dict) or set(contract) != expected:
        raise ValueError(f"Required fields: {sorted(expected)}")
    names = [contract[role] for role in ROLES]
    if not all(isinstance(n, str) and n.strip() for n in names) or len(set(names)) != 3:
        raise ValueError("Use three different object names")
    if contract["axis"] not in ("X", "Y", "Z"):
        raise ValueError("Unknown world axis")
    tol = contract["tolerance_m"]
    if not finite(tol) or tol <= 0:
        raise ValueError("Expected a positive finite tolerance in metres")
    steps = contract["edits_m"]
    if (not isinstance(steps, list) or len(steps) < 2 or not all(map(finite, steps))
            or steps[0] != 0 or len(set(steps)) != len(steps)):
        raise ValueError("Provide zero first, then distinct finite edits in metres")


def score(contract, initial, observations):
    """Compare absolute displacements to an approved starting pose in metres."""
    validate(contract)
    if len(observations) != len(contract["edits_m"]):
        raise ValueError("Missing or unexpected samples")
    for pose in [initial, *observations]:
        if set(pose) != set(ROLES) or any(
            len(v) != 3 or not all(map(finite, v)) for v in pose.values()
        ):
            raise ValueError("Each pose must have three finite XYZ positions")
    axis = "XYZ".index(contract["axis"])
    rows = []
    for delta, pose in zip(contract["edits_m"], observations):
        errors = {}
        for role in ROLES:
            target = list(initial[role])
            if role != "stationary":
                target[axis] += delta
            error = math.dist(target, pose[role])
            if not finite(error):
                raise ValueError("Invalid displacement")
            errors[role] = error
        rows.append({"edit_m": delta, "error_m": errors,
                     "passed": max(errors.values()) < contract["tolerance_m"]})
    return {"passed": all(row["passed"] for row in rows), "samples": rows}


def measure(contract):
    """Use a fresh background process. Never save the modified scene."""
    import bpy
    validate(contract)
    if not bpy.app.background:
        raise RuntimeError("Use a separate Blender background process")
    scale = bpy.context.scene.unit_settings.scale_length
    objects = {role: bpy.context.scene.objects[contract[role]] for role in ROLES}
    moving = objects["moving"]
    if moving.parent or moving.library:
        raise ValueError("The translation control must be local and unparented")
    index = "XYZ".index(contract["axis"])

    def snapshot():
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        return {role: [x * scale for x in obj.evaluated_get(graph).matrix_world.translation]
                for role, obj in objects.items()}

    original = moving.location.copy()
    initial = snapshot()
    poses = []
    try:
        for delta in contract["edits_m"]:
            moving.location[index] = original[index] + delta / scale
            poses.append(snapshot())
    finally:
        moving.location = original
        bpy.context.view_layer.update()
    return dict(scene=Path(bpy.data.filepath).name, blender=bpy.app.version_string,
                contract=contract, initial_m=initial, **score(contract, initial, poses))


def main():
    config, destination = sys.argv[sys.argv.index("--") + 1:]
    contract = json.loads(Path(config).read_text(encoding="utf8"))
    report = measure(contract)
    with Path(destination).open("x", encoding="utf8") as file:
        json.dump(report, file, indent=2, allow_nan=False)
        file.write("\n")
    print("PASS" if report["passed"] else "FAIL", report["scene"])
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
