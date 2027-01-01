# SceneContract

**The door opens. In the exported file, its handle stays behind.**

![In Blender the handle turns with the door. In the exported file the door opens without it](docs/delivery.gif)

Left: a Blender scene that works. Right: the same clip after a normal glTF export, loaded back for the picture. Blender gives no warning and the standard glTF validator reports 0 errors, because the file is valid glTF. SceneContract reads the file and says what broke:

```
FAIL constrained_nla.glb
  ...
  FAIL         Door opens
    Door pull did not stay with the control: up to 824.20 mm off, first failing sample 0.227865 degrees
```

There are two ways to use it.

**Compare an export with its scene.** No setup. SceneContract plays the Blender scene, finds every visible part, and checks that the `.glb` has it, in the same place, at the same size and shape:

```sh
python -m scenecontract scene.blend export.glb --output out
```

The export can also be an OpenUSD file (`.usd`, `.usda`, `.usdc` or `.usdz`). For these, first run `pip install usd-core`. Turn on Animation in Blender's USD export, because it is off by default. Blender also writes the render version of each surface by default. If a surface is smoothed by a different amount for rendering than on screen, choose the viewport settings in the export, or the part fails with a different shape.

**Check an agreed behaviour.** You write down once which parts must follow and which must stay still. SceneContract then moves the controls and measures every listed part, on each new revision and each export.

| Input | What it does | Needs Blender |
|---|---|---|
| `.blend` | Moves each control and measures the parts | Yes |
| `.glb` | Plays each named clip and measures the parts | No |

**Status:** early and experimental. It was called SceneProof until version 2.4. It has been used by its author only. See [what is untested](#what-is-untested).

## Try it

You need Python 3.12 or newer, and Blender for `.blend` scenes. There is nothing else to install, except `usd-core` for OpenUSD files. If Blender is not on your path, pass its location with `--blender`.

```sh
blender --background --factory-startup --python examples/sideboard.py -- demo
python -m scenecontract demo/revision_a.blend examples/sideboard_contract.json --output out_a
python -m scenecontract demo/revision_b.blend examples/sideboard_contract.json --output out_b
```

Revision A passes. Revision B renders identically with its doors closed and fails as soon as the hinged door turns.

Then export the scene and check a delivered file:

```sh
blender --background --factory-startup --python examples/delivery.py -- demo/revision_a.blend exports
python -m scenecontract exports/constrained_nla.glb examples/delivery_contract.json --output out_glb
```

Each run writes `report.json` and a one page `report.html`.

| Exit code | Meaning |
|---:|---|
| 0 | PASS: every tested position met the contract, or every part matched ([what that covers](#what-a-pass-covers)) |
| 1 | FAIL: the contract is broken, or a part does not match |
| 2 | The check could not run, so there is no result |
| 3 | INCONCLUSIVE: something could not be judged. The report says what |

## Compare an export with its scene

The report lists parts that are missing, empty, out of place, a different shape or changing shape only in the scene, lost animation, and files exported at the wrong size. It samples up to 60 frames of the scene's own frame range and allows 1 mm.

* `--tolerance 0.0005` changes the allowed error, in metres.
* `--clip NAME` picks a clip. Without it, the clip with the most motion is checked. If that fails, all clips are tried together and the report says whether that would match.
* `--ignore PART` leaves a part out. The report says so.

**To export a scene that plays as one clip**, set Animation mode to Scene and switch off "Split Animation by Object", which Blender 5.2.6 leaves on. With it on, every object gets its own clip, and a player that runs one clip moves one object. For parts shaped by modifiers, also switch on Apply Modifiers, which drops shape keys on the parts it applies to.

A scene exported as several separate actions will fail against the scene's timeline, even if that was intended.

### What a PASS covers

A PASS in this check means that, for one clip, every visible part with a surface

* is in the file, under its own name and at its real size,
* has its origin and the corners of its bounding box within the allowed error at every sampled frame,
* has the same surface at every sampled frame, within the allowed error, with no faces missing or added.

A PASS says nothing about

* frames between the sampled ones, or other clips in the file,
* a hole or detail smaller than about four times the allowed error, or one with another surface right behind it,
* which way faces point, smoothing, materials, textures, lights, cameras and collisions,
* hidden parts, or extra parts that only the file has.

**Two known gaps.** The search looks at five points on each triangle, so a dent only a little deeper than the allowed error can get a PASS. In a test on outside models, one of 1.33 mm passed at the 1 mm limit. A round part that is only just inside the allowed error can get a FAIL, because the corners of its bounding box travel further than its rim. On one outside model, wheels that were 0.7 to 0.9 mm off were failed at the 1 mm limit.

The result is INCONCLUSIVE at best when a part is bent by a skeleton, reshaped by morph targets, made by instancing, named twice, stored compressed, changed in too many places to search (over 20,000 triangles), or so far from the scene's origin that 32 bit rounding could change the answer. The report names the part and the reason.

## Write a contract

```json
{
  "schema": "scenecontract/2",
  "behaviours": [{
    "name": "Door swings open",
    "control": "Hinged door", "edit": "rotate", "axis": "Z",
    "values": [0, 5, 45, 90],
    "follow": ["Door pull"],
    "fixed": ["Sliding panel", "Top"],
    "tolerance_m": 0.0001
  }]
}
```

* `translate` values are metres and `rotate` values are degrees, along Blender's world axes. `axis` can also be a direction such as `[0.57, 0.82, 0]`. A turn is about the control's own origin, so a door needs its origin on the hinge line. Values start at 0.
* For a `.glb`, add `"clip": "Door opens"` with the name of the animation, or its number if it has no name.
* `--baseline report.json` compares the starting pose with an approved revision.
* `--positions 41` adds evenly spaced positions. It costs almost nothing in a small scene and added 65 percent, about 2 seconds, in one with 13,861 objects.
* `--trust-scripts` lets scripts stored in the scene run. They are blocked by default. Review them first.

Only open scenes you trust. SceneContract never saves the scene and confirms that its checksum is unchanged.

## How it measures

Each part is measured at its origin and the eight corners of its bounding box. The error is the largest distance between where a point is and where a rigid move would put it, so one number in millimetres covers a part that lags, turns, stretches or stays behind. In a `.glb`, parts are measured at every keyframe, halfway between keyframes, and wherever the control passes a listed value.

Blender stores positions as 32 bit floats. When that rounding could change the answer, the verdict is INCONCLUSIVE. A part near the origin also carries the rounding of a parent that is far away, so the far parent counts. At the default 1 mm this starts to matter when a parent is about 1 km from the origin.

## What it cannot see

* Small errors when a turned control sits within about 1 degree of 90 degrees of tilt. Blender's Euler angles lose precision there: up to 0.24 mm in our trials. A correct scene can then fail at a finer tolerance than that. Quaternion rotation avoids it.
* Anything between the tested positions of a `.blend`. The report states the largest gap.
* Whether rigid body physics that is not baked repeats itself. Blender can work the same scene out differently each time it opens, so the same file can fail one check and pass the next. The report says so. Bake the physics first.
* In a contract, a change inside a part's bounding box. In both checks, shape changes from morph targets.
* Everything listed under [what a PASS covers](#what-a-pass-covers).
* Parts you did not list.
* Materials, collisions and image quality.
* Several `.glb` clips played together. Each is judged alone.
* `.gltf` and FBX files, compressed or cubic spline animation, and skinned parts. A contract stops with an error on these, and on USD files.
* In USD files: curves, instancers, skeletons, blend shapes, and surfaces that viewers smooth (subdivision) or that change shape over time. The report lists these parts as not judged, so a file that contains one is INCONCLUSIVE at best.

## What is untested

* Blender on macOS, and any Blender version except 5.2.6 on Windows and Linux.
* `.glb` files made by tools other than Blender. For USD, one other tool was tried: Adobe's glTF converter.
* How often it is wrong on new files. It was run on 176 glTF exports of 44 outside models, passed no faulty export and failed no correct one, after faults that some of these files revealed were fixed ([sections 11 and 12](docs/evaluation.md)). For USD, a test on 17 fresh models passed no faulty file and failed one correct file wrongly, which is fixed. That is too few models to promise much ([section 14](docs/evaluation.md)).
* Contracts on many outside scenes. Twelve were tried, and most animated controls could not be described ([section 11](docs/evaluation.md)).
* Contracts written by anyone but the author.

[docs/evaluation.md](docs/evaluation.md) has the measurements, the mistakes made on the way and what they do not show.

## The export problem

Blender's exporter leaves out motion that a part gets only through a constraint. Its manual suggests Bake All Objects Animations for this, and with separate NLA clips that setting made no difference in Blender 5.2.6. When constrained parts do have their own tracks, clips that overlap are mixed. [This script](repro/overlapping_nla_tracks.py) shows it in one file. Related public reports: [2588](https://github.com/KhronosGroup/glTF-Blender-IO/issues/2588), [2750](https://github.com/KhronosGroup/glTF-Blender-IO/issues/2750).

## Who made this

Nearly all of this code and text was written by AI. OpenAI Codex wrote the first prototype. Claude, by Anthropic, wrote everything after it, and ran the experiments. Christian Lunsford directed the work and decides what is released. [AUTHORSHIP.md](AUTHORSHIP.md) lists who did what and is updated as that changes.

## Tests

```sh
python -m unittest discover -s tests -t .
```

Set `SCENECONTRACT_BLENDER` to a Blender executable to add the end to end tests.

## License

[GPL-3.0-or-later](LICENSE). Blender asks for a GPL compliant license on published scripts that use its Python API. Reports that the tool writes about your scenes are yours.
