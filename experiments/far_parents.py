"""How much rounding does a chain of far parents add? Runs inside Blender.

Usage: blender --background --factory-startup --python experiments/far_parents.py -- NEW.csv SEED [SEED ...]
Correct parts near the origin hang under one or more parents that lie far away. The parents are
stored the way importers store them (no parent inverse) or the way Blender's own command does.
Every scene is right, so all error is rounding. `worst_steps` is that error in float32 steps of the
largest coordinate in the chain. "above" hangs whole parts under parents that stay still, and
"between" puts the far parents between a moving part and its child. scoring.py allows NOISE_STEPS
plus LINK_STEPS for each parent.
"""
import csv
import itertools
import json
from pathlib import Path
import random
import sys
import tempfile

import bpy
from mathutils import Euler, Matrix

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]
from faults import empty_scene, parts  # noqa: E402
from scenecontract import snapshot  # noqa: E402
from scenecontract.compare import compare  # noqa: E402
from scenecontract.probe import measure  # noqa: E402
from scenecontract.scoring import LINK_STEPS, NOISE_STEPS, score_behaviour  # noqa: E402

TOLERANCE = 1e-5


def hang(objects, rng, distance, links, inverse, above=None):
    """Put a chain of turned, far away empties above the objects without moving them."""
    for n in range(links):
        empty = bpy.data.objects.new(f"Far{n}", None)
        bpy.context.scene.collection.objects.link(empty)
        empty.parent = above
        empty.matrix_world = Matrix.Translation([rng.uniform(-distance, distance) for _ in range(3)]) \
            @ Euler([rng.uniform(-3, 3) for _ in range(3)]).to_matrix().to_4x4()
        bpy.context.view_layer.update()
        above = empty
    for obj in objects:
        world = obj.matrix_world.copy()
        obj.parent = above
        obj.matrix_parent_inverse = above.matrix_world.inverted() if inverse else Matrix()
        obj.matrix_world = world
    bpy.context.view_layer.update()


def edit_check(edit, axis, limit, rng):
    # Blender's Euler angles lose precision near 90 degrees of tilt, which is not what is measured here
    panel = bpy.data.objects["Panel"]
    world, panel.rotation_mode = panel.matrix_world.copy(), "QUATERNION"
    panel.matrix_world = world
    bpy.context.view_layer.update()
    b = {"name": "n", "control": "Panel", "edit": edit, "axis": axis, "compare": "bounds",
         "follow": ["Pull"], "fixed": ["Side"], "tolerance_m": TOLERANCE,
         "values": [0, *(rng.uniform(-limit, limit) for _ in range(10))]}
    m = measure(b, 1.0)
    result = score_behaviour(b, m["initial"], m["poses"], m["returned"], 1.0, m["chains"])
    return result["verdict"], [(o["error_m"], o["noise_m"], m["chains"][n][1])
                               for s in result["samples"] for n, o in s["objects"].items()]


def depth(obj):
    return 1 + depth(obj.parent) if obj.parent else 0


def export_check(edit, rng, folder):
    panel, scene = bpy.data.objects["Panel"], bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 6
    path = "location" if edit == "translate" else "rotation_euler"
    for frame in range(1, 7):
        rest = panel.matrix_basis.copy()
        turn = Matrix.Translation([rng.uniform(-.3, .3) for _ in range(3)]) if edit == "translate" \
            else Matrix.Rotation(rng.uniform(-.3, .3), 4, "Z")
        panel.matrix_basis = rest @ turn
        panel.keyframe_insert(path, frame=frame)
        panel.matrix_basis = rest
    job, out, glb = (str(Path(folder) / n) for n in ("job.json", "out.json", "a.glb"))
    bpy.ops.export_scene.gltf(filepath=glb, export_animation_mode="SCENE", export_apply=True)
    Path(job).write_text(json.dumps({"token": "", "frames": 6, "tolerance": TOLERANCE, "export": glb}))
    sys.argv = ["blender", "--", job, out]
    snapshot.main()
    result = compare(glb, json.loads(Path(out).read_text()), TOLERANCE)
    return result["verdict"], [(p["place_error_m"], p["place_noise_m"], depth(bpy.data.objects[n]))
                               for n, p in result["parts"].items()]


if __name__ == "__main__":
    out, *seeds = sys.argv[sys.argv.index("--") + 1:]
    rows = []
    for check, place, inverse, links, distance in itertools.product(
            ("edit", "export"), ("above", "between"), (False, True), (1, 3, 7), (0, 100, 1000, 10000)):
        verdicts, steps = [], []
        for seed in seeds:
            for edit, axis, limit in (("translate", "X", .5), ("rotate", "Z", 120)):
                rng = random.Random(f"{seed} {check} {place} {inverse} {links} {distance} {edit}")
                empty_scene()
                panel, pull, side = parts(offset=rng.random())
                if place == "above":
                    hang([panel, side], rng, distance, links, inverse)
                else:  # the far parents move with the panel
                    hang([pull], rng, distance, links, inverse, panel)
                with tempfile.TemporaryDirectory() as folder:
                    verdict, cells = edit_check(edit, axis, limit, rng) if check == "edit" \
                        else export_check(edit, rng, folder)
                verdicts.append(verdict)
                steps += [e / n * (NOISE_STEPS + LINK_STEPS * k) for e, n, k in cells if n]
        rows.append({"check": check, "far_parents": place, "stored_inverse": inverse, "parents": links,
                     "distance_m": distance, "scenes": len(verdicts), "measurements": len(steps),
                     "worst_steps": round(max(steps), 2), "pass": verdicts.count("PASS"),
                     "fail": verdicts.count("FAIL"), "inconclusive": verdicts.count("INCONCLUSIVE")})
    with open(out, "x", newline="") as file:
        writer = csv.DictWriter(file, rows[0])
        writer.writeheader()
        writer.writerows(rows)
