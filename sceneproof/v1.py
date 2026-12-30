"""Version 1 contract check and scoring, copied unchanged from the original prototype."""
import math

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


