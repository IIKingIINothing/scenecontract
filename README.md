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

**Check an agreed behaviour.** You write down once which parts must follow and which must stay still. SceneContract then moves the controls and measures every listed part, on each new revision and each export.

| Input | What it does | Needs Blender |
|---|---|---|
| `.blend` | Moves each control and measures the parts | Yes |
| `.glb` | Plays each named clip and measures the parts | No |

**Status:** early and experimental. It was called SceneProof until version 2.4. It has been used by its author only. See [what is untested](#what-is-untested).

## Try it

You need Python 3.12 or newer, and Blender for `.blend` scenes. There is nothing else to install. If Blender is not on your path, pass its location with `--blender`.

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
| 0 | Every tested position met the contract |
| 1 | The contract is broken |
| 2 | The check could not run, so there is no result |
| 3 | Inconclusive: rounding is too large for this tolerance, or the scene's scripts were blocked |

## Compare an export with its scene

The report lists parts that are missing, empty, out of place or a different shape, lost animation, and files exported at the wrong size. It samples up to 60 frames of the scene's own frame range and allows 1 mm.

* `--tolerance 0.0005` changes the allowed error, in metres.
* `--clip NAME` picks a clip. Without it, the clip with the most motion is checked. If that fails, all clips are tried together and the report says whether that would match.
* `--ignore PART` leaves a part out. The report says so.

**To export a scene that plays as one clip**, set Animation mode to Scene and switch off "Split Animation by Object", which Blender 5.2.6 leaves on. With it on, every object gets its own clip, and a player that runs one clip moves one object. For parts shaped by modifiers, also switch on Apply Modifiers, which drops shape keys on the parts it applies to.

A scene exported as several separate actions will fail against the scene's timeline, even if that was intended. Parts bent by a skeleton, reshaped by morph targets or made by instancing are listed as not checked, and the verdict is then INCONCLUSIVE at best. The surface of each rigid part is also compared at the first frame, at up to 200 points from each side, so a change smaller than the spacing of those points can be missed.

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

Blender stores positions as 32 bit floats. When that rounding could change the answer, the verdict is INCONCLUSIVE.

## What it cannot see

* Anything between the tested positions of a `.blend`. The report states the largest gap.
* In a contract, a change inside a part's bounding box. In both checks, shape changes from morph targets.
* Parts you did not list.
* Materials, collisions and image quality.
* Several `.glb` clips played together. Each is judged alone.
* `.gltf`, FBX and USD files, compressed or cubic spline animation, and skinned parts. These stop with an error.

## What is untested

* Blender on macOS, and any Blender version except 5.2.6 on Windows and Linux.
* Exported files made by tools other than Blender.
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
