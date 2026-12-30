"""Read and check contracts. Version 1 contracts are accepted and converted."""
import math

from . import v1

SCHEMA = "scenecontract/2"
FIELDS = {"name", "control", "edit", "axis", "values", "follow", "fixed", "tolerance_m"}


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _names(value):
    return (isinstance(value, list) and all(isinstance(n, str) and n.strip() for n in value)
            and len(set(value)) == len(value))


def normalize(data):
    """Return a version 2 contract, or raise ValueError saying what is wrong."""
    if isinstance(data, dict) and "schema" not in data:
        v1.validate(data)
        return {"schema": SCHEMA, "behaviours": [{
            "name": f"{data['moving']} along {data['axis']}", "control": data["moving"],
            "edit": "translate", "axis": data["axis"], "values": data["edits_m"],
            "follow": [data["follower"]], "fixed": [data["stationary"]],
            "tolerance_m": data["tolerance_m"], "compare": "origin"}]}
    if not isinstance(data, dict) or set(data) != {"schema", "behaviours"}:
        raise ValueError("A contract has exactly two fields: schema and behaviours")
    if data["schema"] != SCHEMA:
        raise ValueError(f"Unknown schema {data['schema']!r}. Expected {SCHEMA!r}")
    if not isinstance(data["behaviours"], list) or not data["behaviours"]:
        raise ValueError("List at least one behaviour")
    result = [_behaviour(item, i) for i, item in enumerate(data["behaviours"], 1)]
    if len({b["name"] for b in result}) != len(result):
        raise ValueError("Give each behaviour a different name")
    return {"schema": SCHEMA, "behaviours": result}


def add_positions(contract, count):
    """Add evenly spaced positions across each tested range, ends included."""
    if type(count) is not int or count < 2:
        raise ValueError("positions must be a whole number of at least 2")
    for b in contract["behaviours"]:
        low, high = min(b["values"]), max(b["values"])
        even = (low + (high - low) * i / (count - 1) for i in range(count))
        b["values"] = b["values"] + [v for v in even
                                     if all(abs(v - w) > 1e-9 for w in b["values"])]
    return contract


def _behaviour(item, number):
    where = f"Behaviour {number}"
    if not isinstance(item, dict) or not FIELDS <= set(item) <= FIELDS | {"compare", "clip"}:
        raise ValueError(f"{where}: required fields are {sorted(FIELDS)}, optional are compare and clip")
    b = {"compare": "bounds", **item}
    if not isinstance(b["name"], str) or not b["name"].strip():
        raise ValueError(f"{where}: name is empty")
    where = f"Behaviour {b['name']!r}"
    if not _names(b["follow"]) or not _names(b["fixed"]) or not _names([b["control"]]):
        raise ValueError(f"{where}: control, follow and fixed need distinct object names")
    if not b["follow"] and not b["fixed"]:
        raise ValueError(f"{where}: name at least one object to follow or stay fixed")
    everyone = [b["control"], *b["follow"], *b["fixed"]]
    if len(set(everyone)) != len(everyone):
        raise ValueError(f"{where}: an object can have only one role")
    if b["edit"] not in ("translate", "rotate"):
        raise ValueError(f"{where}: edit is translate (metres) or rotate (degrees)")
    free = (isinstance(b["axis"], list) and len(b["axis"]) == 3 and all(map(_number, b["axis"]))
            and any(b["axis"]))
    if not free and b["axis"] not in ("X", "Y", "Z"):
        raise ValueError(f"{where}: axis is X, Y, Z or three numbers, in world space")
    if b["compare"] not in ("bounds", "origin"):
        raise ValueError(f"{where}: compare is bounds or origin")
    if "clip" in b and not (isinstance(b["clip"], str) and b["clip"].strip()
                            or type(b["clip"]) is int and b["clip"] > 0):
        raise ValueError(f"{where}: clip is an animation's name, or its number starting at 1")
    if not _number(b["tolerance_m"]) or b["tolerance_m"] <= 0:
        raise ValueError(f"{where}: tolerance_m must be a positive number of metres")
    values = b["values"]
    if (not isinstance(values, list) or len(values) < 2 or not all(map(_number, values))
            or values[0] != 0 or len(set(values)) != len(values)):
        raise ValueError(f"{where}: values start with 0, then distinct finite numbers")
    if b["edit"] == "rotate" and max(map(abs, values)) >= 180:
        raise ValueError(f"{where}: rotations must stay within 180 degrees either way")
    return b
