# Evaluation, December 30, 2026

The measurements were made while the tool was called SceneProof. The rename in version 2.4 changed no logic.

All runs used Blender 5.2.6 LTS and Python 3.13 on a Windows 11 desktop, on the processor. Claude wrote the code, chose the tests and ran them, so nothing here is independent evidence unless it says so.

## 1. The original reproduces

"The original" is the first prototype, kept in `original_v1`. Its ten tests pass. The original demo gives pull errors of 0, 0, 0, 10, 50 and 150 mm for the limited cabinet and 0 for the working one. Its author had recorded these on Blender 4.3.2 for Linux. This run extends them to Blender 5.2.6 for Windows. Version 2 gives the same numbers from the same contract within 0.001 mm.

## 2. Original against version 2 on 21 designed scenes

Fourteen scenes are broken by construction and seven work. Both versions got the same edits and tolerance (0.01 mm). The original received the closest contract it can express. Full table: [evidence/comparison.csv](../evidence/comparison.csv).

| | Original | Version 2, default | Version 2, with the matching option |
|---|---:|---:|---:|
| Broken scenes caught (of 14) | 6 | 10 | 12 |
| Broken scenes passed | 7 | 3 | 2 |
| Broken scenes with no verdict | 1 | 1 | 0 |
| Working scenes passed (of 7) | 3 | 5 | 6 |
| Working scenes failed in error | 2 | 0 | 0 |
| Working scenes with no verdict | 2 | 2 | 1 |

The matching option is `--trust-scripts` for the two scripted scenes and `--baseline` for the shifted assembly.

**Read these counts as a feature checklist.** The scenes were written by the author of version 2, who already knew the gaps in the original. They show which kinds of fault each version can see. They say nothing about how often such faults occur in real projects.

What the original got wrong:

* It passed a pull that turned in place, a pull that stretched, and a second pull that was left behind.
* It passed a scene whose fault lived in a scripted driver. The original blocks scripts, which is right, and gave no sign that the scene had changed as a result.
* It failed a correct scene 2 km from the origin, because rounding there is larger than the tolerance.

What version 2 still misses: a fault between samples, and a shape change inside a part's bounds. Both are kept as tests.

## 3. How much rounding to allow

Correct scenes were measured at distances from 0 to 10 km, in three unit scales, for slides and turns. Any error in them is rounding.

* The first setting allowed 4 float steps. One of the first 54 trials used 90 percent of it, which left too little room.
* On 540 more scenes at 4 steps the worst used 74 percent.
* The allowance was doubled to 8 steps and checked on another 540 new scenes (68,040 measurements). The worst used 41 percent. None was failed in error. See [evidence/precision.csv](../evidence/precision.csv).
* The cost: at 0.01 mm, metre scale scenes are inconclusive from 30 m out, and centimetre scale scenes from 10 m out.

**Far parents.** Version 2.6.0 set the allowance from where the part itself is. A part near the origin whose parent is far away carries the parent's rounding, so correct scenes got FAIL. The allowance now uses the largest coordinate in the chain of parents and adds 4 steps for each parent.

Correct scenes were made with 1, 3 or 7 turned parents, 0 to 10 km away, at a tolerance of 0.01 mm. There are 576 for each check. Fixed code: [evidence/far_parents.csv](../evidence/far_parents.csv).

| check | version | PASS | FAIL (wrong) | INCONCLUSIVE |
|---|---|---|---|---|
| contract | 2.6.0 | 323 | 245 | 8 |
| contract | fixed | 252 | 0 | 324 |
| export | 2.6.0 | 165 | 404 | 7 |
| export | fixed | 144 | 0 | 432 |

* On other scenes with up to 8 parents, the worst error used 81 percent of the allowance.
* The cost: some correct scenes that passed before now get no verdict. At the default 1 mm nothing changes with parents 100 m away. In 240 scenes with parents 1 km away, 2.6.0 failed 1 and passed 239. The fixed code fails none, passes 52 and gives 188 no verdict.
* On the 176 exports of 44 outside models at 1 mm, 2.6.0 and the fixed code placed all 28,208 parts alike and gave the same verdict on each. Only the placement rule differs between them, so surfaces were not searched again. The complete version 2.7.0 was later run on all of them, surfaces included, and no verdict changed.
* Parents that stay still in every tested pose add nothing in a contract check, except where the part is stored relative to them without a parent inverse.
* These scenes use quaternion rotation for the control. With Euler angles close to 90 degrees of tilt, Blender itself places the control up to 0.24 mm off in our trials, which can fail a correct scene. That is not fixed.

## 4. The three behaviour demonstration

Revision B replaces one parent link with a copy location constraint. The closed renders of A and B are identical in every pixel at 1280 by 720. SceneContract fails B at 5 degrees and reports 212.36 mm at 90 degrees. By hand, the end of a 300 mm bar that does not turn is off by 150 x √2 = 212.13 mm, and the bar's 14 mm thickness accounts for the rest.

Three timed runs of the whole check took 0.81, 0.76 and 0.79 seconds.

## 5. Real exports that lose or mix motion

The scene, clips and contract were made for this test. The behaviour is that of Blender 5.2.6 with its bundled glTF exporter 5.2.42. The constrained version of the sideboard follows the descriptions in public issues 2588 and 2750. The reporters' own files were not downloaded, so their exact cases are not confirmed here.

The two pulls are held by Child Of constraints. SceneContract passes this scene in Blender. Three clips are then exported in one file: panel left, panel right, door opens.

| Export | Left | Right | Door | Validator errors |
|---|---|---|---|---:|
| Pulls parented, NLA tracks (working control) | PASS | PASS | PASS | 0 |
| Constraints, default settings | 700 mm | 700 mm | 824.2 mm | 0 |
| Constraints, default settings and Bake All Objects | 700 mm | 700 mm | 824.2 mm | 0 |
| Constraints, NLA tracks | 700 mm | 700 mm | 824.2 mm | 0 |
| Constraints, NLA tracks and Bake All Objects | 700 mm | 700 mm | 824.2 mm | 0 |
| Constraints, NLA tracks, placeholder tracks on the pulls | 1400 mm | PASS | PASS | 0 |

These are two different problems:

1. **Motion left out.** The pulls have no keyframes of their own, so the exporter writes no motion for them. Without Bake All Objects that is the documented default. The Blender manual calls the option "Useful when some objects are constrained without being animated themselves." With NLA tracks it made no difference: the two files are identical byte for byte. In every case the export gave no warning.
2. **Motion mixed between clips.** The last row uses the workaround from issue 2588. The left clip carries the pull's motion from the right clip, so the pull travels the wrong way. This matches the fault described in 2588. Issue 2750 describes the same mixing and a repository collaborator replied "Confirmed".

By hand: the far edge of the pull is 0.583 m from the hinge, and staying put through 90 degrees leaves it 0.583 x √2 = 0.824 m away.

With only one clip in the scene, three of eight setting combinations kept the pull on the door: Scene mode with or without Bake All Objects, and Active Actions with Bake All Objects ([table](../evidence/export_settings.csv)). In Actions mode with Bake All Objects the pull's motion is saved under a second clip name, so a player that runs only "Door opens" shows the fault. For several separate clips, parenting the pulls was the only arrangement tested that worked.

Checks on the reader itself: part origins matched Blender's own glTF importer within 0.0001 mm on all six files, at every fourth keyframe ([data](../evidence/importer_agreement.csv)). Only the parented file tests a part carried by a turning parent. In the others the parts sit at the top level. Unit tests cover a turn, a slide, interpolation and unreadable files with values worked out by hand.

The validator does its own job correctly here. It tests whether a file follows the glTF standard, and these files do.

## 6. What more positions cost

Twelve shuffled repeats on the sideboard, three behaviours each, including starting Blender ([data](../evidence/probe_cost.csv)):

| Positions per behaviour | Median seconds | Range | Added time |
|---:|---:|---|---:|
| 5 | 0.590 | 0.565 to 0.605 | |
| 41 | 0.620 | 0.605 to 0.701 | 5.0 percent |
| 201 | 0.694 | 0.675 to 0.725 | 17.6 percent |

The probe study set a rule before this run: stop if 41 positions add more than 10 percent. An independent review by ChatGPT timed checks inside an open Blender 4.3.2 and found 41 positions failed that rule, while the whole run was still unmeasured. Both were then measured here, on a second small scene and on a real one ([data](../evidence/cost)).

| Scene | Timed | 5 positions | 41 positions | 201 positions |
|---|---|---:|---:|---:|
| Cabinet, 1 behaviour | Whole run | 0.846 s | 0.842 s | 0.881 s |
| Cabinet, 1 behaviour | Scene already open | 1.3 ms | 5.9 ms | 27.0 ms |
| Apartment, 13,861 objects, 3 behaviours | Whole run | 3.43 s | 5.68 s | 16.32 s |
| Apartment, 13,861 objects, 3 behaviours | Scene already open | 0.56 s | 3.12 s | 14.59 s |

**The 5 percent figure does not carry over to large scenes.** In a tiny scene, starting Blender hides the cost. In the apartment, 41 positions add 65 percent and break the rule. So `--positions` stays optional and off by default. The absolute cost is about 2 seconds for three behaviours, which is still short next to a manual check. Medians are of 10 whole runs for the cabinet, 5 for the apartment, and 10 for each open scene.

With 41 positions the narrow dip that the default samples miss is caught. That fault is 10 mm wide and the spacing is 10 mm, with a sample exactly on its peak. A narrower fault could still slip through.

## 7. The mixed clips, narrowed down

ChatGPT built its own small test of issue 2588 on Blender 4.3.2: an empty and a cube with two tracks. Run twice here on Blender 5.2.6, it gives the same table: the clip on the lower track is wrong by 360.56 mm and the other is right, in both track orders.

With three tracks, two of three clips are wrong. The topmost track is the only one that exports correctly. The review described the first track as the wrong one, which is the two track case of this.

The exporter's source explains it. Before baking an object it isolates that object's own tracks. The tracks of the object it is constrained to all stay on. That predicts that muting all but one track on the target gives the same motion in every clip, and it does. [repro](../repro/overlapping_nla_tracks.py) is a self contained script. No fix has been written or tested.

## 8. First run on scenes that were not built for this test

Four finished scenes from Christian Lunsford's own studio work, made for still images. The scene files are private and are not included. Copies were used. Contracts were written after reading each scene's part list, and the expected verdicts were saved before any check ran. All nine matched ([data](../evidence/real_scenes.csv)).

| Scene | Objects | Parented | Behaviours that held |
|---|---:|---:|---|
| Apartment | 13,861 | 1,188 | 3 of 3 |
| Aircraft cabin | 1,137 | 14 | 1 of 2 |
| Bedroom | 6,482 | 0 | 0 of 3 |
| Kitchen | 6,454 | 0 | 0 of 1 |

The failures are plain: the stool's frame moves and its seat stays, the armchair's frame leaves its upholstery, the door leaves its latch. After the loose parts were parented on a second copy, all five passed, and a baseline comparison confirmed that no checked part had moved at rest.

What this does and does not show:

* The checker handles real scenes of this size, and it gave no false alarm on the four behaviours that should hold.
* These scenes were made for pictures, which come out right without any parenting. A failure here means "not ready for a client who wants to move things". It is not a fault in the images.
* The behaviours were chosen by hand, by the tool's author, from part names. The counts are no estimate of how common this is.
* A person could have found these five by looking at the parenting. The prediction shows that. The value to test next is on scenes with constraints and drivers, where it is harder to see.
* The shade contract is debatable. Real fabric unrolls, so a well made shade might rightly fail it.
* None of the four scenes contains a constraint, driver or animation, so nothing here tests those in real work.

## 9. A false failure in versions 2.1 and 2.2, fixed in 2.3

The `.glb` check asks whether a clip reaches the largest and smallest listed values. It looked only at keyframes and the points halfway between them. A clip that slides 200 mm in one move passes 105 mm, but the samples were 0, 100 and 200 mm, so the check said 105 mm was never reached. A ChatGPT review reported this and it was reproduced here.

Version 2.3 finds the moment the control passes each listed value and measures every part there, on every pass. A position beyond the move still fails. So does one that a stepped clip jumps over. Both cases have tests.

No earlier result was affected. All 14 exported files behind section 5 were checked again with the same verdicts and errors, because their listed end positions are keyframes. The `.blend` check moves the control to each listed value directly and never had this fault.

**Checking continuously between keyframes was considered and left out.** A baked part that is right at two keyframes drifts most near the middle. In 400 random cases for each step size, the halfway point saw at least 99.9 percent of the worst drift for turns up to 15 degrees between keyframes, 99.5 percent at 45 and 96.7 percent at 90 ([script](../experiments/between_keyframes.py)). Exporters usually write a key on every frame, where turns are far smaller. The remaining risk is a close call in a clip with very few keys. These cases assume that both parts have keys at the same times.

## 10. Scenes and models made by other people

Plans, expected results and the selection rule were written before the checks.

**Three finished product models** from the Khronos sample collection (a refrigerator, a covered dish and a watch) had no motion faults. Two of them could not be described by version 2.4, one for a clip without a name and one for a slanted hinge. Version 2.5 handles both.

**One mechanical bike rig**, chosen because it is driven by expressions, lost all its animation and its chain in a default export and came out 1,000 times too large. The glTF validator reported 0 errors.

**A search with a fixed rule** covered eight GitHub queries. Of 305 repositories, 39 owners had an openly licensed `.blend` of suitable size. Five of those files showed a part that moves without a skeleton. One of the five had nothing with a surface that moves, which leaves four real tests:

| | Default export | Scene mode, modifiers applied |
|---|---:|---:|
| Matches when one clip is played | 0 of 4 | 2 of 4 |
| Fails with one clip, matches with all clips together | 2 of 4 | |
| Fails | 2 of 4 | 1 of 4 |
| Not fully checked, because of a skeleton | | 1 of 4 |

One of the two that match only together also has four parts bent by a skeleton, which were not checked. One of the failures is a scene with alternative actions, which its maker may have meant to export separately. The single failure in the last column is one part of 243 that loses a constant rotation. **Four files are too few for a rate.** They show that the default export and the scene's own playback often differ. They do not show how often a client would be affected.

## 11. Twenty four animated models made by other people

The plan, the selection rule and the predictions were frozen before any file was opened. Of 1,206 GitHub repositories found, the files of 400 owners were tried in a fixed order, and 24 files had parts that move without needing a skeleton. Each was exported by Blender 5.2.6 on Linux in four ways, and version 2.5.0 checked all 96 exports. The right answers came from a separate script that follows points on every part through Blender's own importer.

| Export | Exports with a fault | Caught | False alarms | No verdict |
|---|---:|---:|---:|---:|
| Default | 22 of 24 | 21 | 0 of 2 | 2 |
| Scene mode, modifiers applied | 20 of 24 | 19 | 0 of 4 | 3 |
| Default, modifiers applied, Bake All Objects | 21 of 24 | 20 | 0 of 3 | 3 |
| Scene mode, modifiers applied, one clip | 8 of 24 | 8 | 0 of 16 | 4 |

The faults in the first three rows are mostly one thing: the motion is split into a clip per object, and only one clip plays. With all clips played together, 5, 16 and 11 files match. The last row was added after seeing the first three.

By part, version 2.5.0 was less good. It passed 95 faulty parts in 5 files and failed 5 correct parts in 2 files:

* **Cables bent by hooks.** Blender does not refresh the bounds of a bent curve, and the checker trusted them.
* **Changes inside a part's bounds**, such as bevels left out by the default export.
* **Physics.** The checker skipped frames. Blender's physics is only right when each frame is played in turn, so falling parts seemed to stand still.

Version 2.6 fixes these. It gives the right answer for every part it can judge in the same 96 exports. **Those are the files that revealed the faults, so this is no estimate for new files.** Section 12 has the test on new ones.

A short script that compares part origins at three frames flagged 54 of the 71 faulty exports (three of those because Blender could not import the file) and 3 of the 25 correct ones. In the one clip exports it flagged 2 of 8. The glTF validator flagged 3 of 71.

**Contracts.** Twelve were written by Claude from object names and parenting. On the `.blend` files 4 passed at the first try and 9 after corrections. Every correction was an error in the contract. Three could not be described, because the control is a bone, sits on a path or is driven by a constraint. On the exported files only 3 of the 12 controls slide or turn on one axis, which is all a contract can describe.

**No person was timed in this test.** Whether this is faster than looking is still unknown.

## 12. Twenty more models, and what the first three fixes missed

**The three fixes in section 11 were made after seeing those 24 models.** So the plan for a second set was frozen, and the code was fixed at commit d6d0a24, before any new file was searched for. The rules were the same with 24 new search words, and owners from the first set were left out. The search ran out of owners at 20 files, short of the 24 planned. Version 2.5.0 and that commit checked the same 80 exports.

| Export | Exports with a fault | Caught | No verdict | Passed | False alarms | Correct, no verdict |
|---|---:|---:|---:|---:|---:|---:|
| Scene mode, modifiers applied, one clip | 6 of 20 | 3 | 3 | 0 | 0 of 14 | 2 |
| Default | 20 of 20 | 19 | 1 | 0 | 0 of 0 | 0 |
| Scene mode, modifiers applied | 19 of 20 | 18 | 1 | 0 | 0 of 1 | 0 |
| Default, modifiers applied, Bake All Objects | 19 of 20 | 18 | 1 | 0 | 0 of 1 | 0 |

A simple script that compares part origins at three frames flagged 2 of the 6 faulty exports in the first row, 17 in each of the others, and no correct one. By export, both versions gave the same verdicts. By part they differed: version 2.5.0 passed 201 faulty parts in the default exports of three files, and the new commit passed none. Both failed the same 23 correct parts:

* **Stepped keys, 11 parts in one file.** Files store times as 32 bit floats, so a frame could seem to fall just before its own key and the part was read one frame late. This is fixed.
* **Turning wheels, 12 parts in one file.** The check follows the corners of a part's bounding box, and the corners of a round wheel travel further than its rim. Errors of 0.7 to 0.9 mm on the surface were measured as 1.0 to 1.3 mm at the corners. This is a known limit: close to the allowed error, the check is stricter than the surface itself.

Both files also had real faults, so no correct export was failed.

**Three wrong passes were then found by other tests**, with made up files. All three were also in version 2.5.0, and neither set of models had shown them:

* A position stored as "not a number" passed. It now fails.
* A part was judged on its worst frame only. If another frame was too far from the origin to judge, the part still passed. It now gets no verdict.
* A mesh with missing faces passed when its corner points were still there. Every triangle that differs between the two sides is now searched, up to 20,000 for each part. Beyond that, or when the surface is stored compressed, the part gets no verdict.

**The final code was run again on all 176 exports from both sets.** No verdict on an export changed and no correct part was newly failed. The 11 stepped parts are now right. One correct part went from PASS to no verdict, because its surface differs in more than 20,000 triangles.

**One face was then removed from a part that had passed**, in one export of each model where that was possible and the check takes under 30 seconds. The face was picked at random among those more than 8 mm across, by inscribed circle. Of 39 files, the final code failed 37, passed 2 and gave no verdict on 0. In the two that passed, another surface of the same part lies within 0.5 mm of the removed face, which is inside the allowed 1 mm. The code before this fix failed 3 and passed 36.

These last fixes came after seeing both sets, so the clean result on them is again no estimate for new files.

## 13. A part that changes shape later

Version 2.6.0 compared surfaces at the first frame only. A dent that appeared later passed if the part's bounding box stayed the same. The surface is now followed through every sampled frame. The idea came from a check by corner movement, but corners can slide along a flat surface without changing it. So movement only decides when to look, and the search from section 12 decides the verdict.

* **Eleven made up scenes, all judged right.** Dents of 5 and 1.5 mm, a dent under a stretched part, a hole that opens and a wave fail. A dent of 0.8 mm, a dent under a squashed part, corners that slide in a flat face, a mesh that gets finer, a part that grows and a part that shrinks away pass. A twelfth case, a face that disappears while every corner stays, is in the tests.
* **The 176 exports of 44 outside models.** No verdict changed on any export or on any of the 28,208 parts. This is thin evidence against false alarms: in one export each of 41 models, only 2 of 5,096 passing parts changed shape by more than 0.01 mm. The made up scenes test that side harder.
* **One late dent was planted in a passing part of 41 outside models**, at a random corner. The dents were measured separately. Of 40 over 1 mm, 2.6.0 caught 7, through the bounding box. The new code catches 39. The 41st dent is 0.08 mm deep and passes. See [evidence/late_dents.csv](../evidence/late_dents.csv).
* **The miss** is a dent of 1.33 mm. The search looks at five points on each triangle and found 0.33 mm. In the ones it caught, it found 54 to 100 percent of the true depth. So a gap just over the allowed error can pass.
* **The cost:** 21 percent more time in nine runs on seven models (73 to 89 seconds in total).

The planted dents came after the code was written, and nothing was changed because of them.

## 14. OpenUSD files

Version 2.7.0 can compare a scene with a USD export. It reads the file with Pixar's own library. Truth in both tests below was decided by a separate checker that shares no code with SceneContract and follows sample points of every part, at 1 mm.

**First test: 120 files from the 24 models of section 11**, 48 of them written by Adobe's glTF converter.

| | Files | FAIL | No verdict | PASS |
|---|---:|---:|---:|---:|
| Faulty | 62 | 59 | 3 | 0 |
| Correct | 49 | 0 | 16 | 33 |
| The separate checker could not decide | 9 | 5 | 4 | 0 |

Two faults of the tool were found in these files and then fixed, so this is no estimate for new ones.

**Second test: 17 fresh models, 83 files.** The plan and the code were frozen before any of these models was opened. The aim was 30 models, and the search found 17.

| | Files | FAIL | No verdict | PASS |
|---|---:|---:|---:|---:|
| Faulty | 62 | 56 | 6 | 0 |
| Correct | 21 | 5 | 2 | 14 |

* **The five correct files that failed were examined.** In four the tool was right and the separate checker was blind to the fault. One was a real false alarm: the tool read the file a hair beside a stored moment, and rounding moved a distant planet by 35 mm.
* **Few models.** In the two main groups, of 12 and 7 faulty files, none passed. The true share that passes could still be up to 24 and 35 percent (95 percent ranges).
* **Planted faults.** The frozen code caught 15 of 15 missing faces and 12 of 12 parts left behind. It caught 0 of 12 shapes that were told to ignore their part's movement.
* **Three changes came after this test:** the false alarm is gone, shapes that ignore their part get no verdict, and the report says when physics is not baked. Results with them are no estimate for new files.

**Parts with Y up axes.** Converters often store each part with Y up axes of its own. Files were rewritten that way by a separate script and checked against their scenes. All 11 made up scenes of section 13 were judged right, as with the plain files. In 31 of the outside models of section 13 that could be checked quickly, the same late dents were planted. 30 were caught, in the plain and the Y up files alike, and the undented part passed each time. The 31st is in a smoothed part, which gets no verdict. See [evidence/late_dents_usd.csv](../evidence/late_dents_usd.csv).

**Physics that is not baked** can differ each time Blender opens a scene. One outside scene ended in 4 states in 10 identical runs of Blender 5.2.6, so the same file passed in some checks and failed in others.

What the exports themselves got wrong: Blender's USD export has animation off by default, so every moving model arrived still. Three scenes with a small unit scale arrived 1,000 times too large.

## Mistakes found on the way

* The first comparison of the bike looked only at positions. It called a file perfect while the chain was missing, and called a repair complete while 38 parts had lost their smoothing and bevels. The comparison in version 2.5 checks shape and found both.
* The first build of the demo saved revision B with its door pull 669 mm out of place, because the script read a position before Blender had updated it. The baseline comparison caught it. It was a real mistake, outside the designed set.
* The first error messages quoted a line of source code. A test caught this.
* A malformed baseline made the command exit with 1, the code for a broken contract. A final review by another AI reviewer caught it. It now exits with 2 and has a test.
* The first check of the reader against the importer showed a 696 mm disagreement. The test was wrong: Blender kept the last pose of a previous clip. Loading each clip fresh fixed it.
* The first side by side render compared two different door angles, because the clip eases in and out. Both sides now play the same keyframes.
* The first report listed two passing tables before the failure. Failures now come first.

## Not yet tested

The `.glb` reader on files made outside Blender. Blender on macOS, and any Blender except 5.2.6. All 116 tests of version 2.7.0 pass with Blender 5.2.6 on Linux and on Windows 11. The tests that need only Python pass on Windows with Python 3.13 and on Linux with 3.12 and 3.13. Older Python versions are untested.

## Next

1. Try real scenes that contain constraints, drivers or animation, with a contract written by someone else. Record setup minutes, false alarms and faults found. If writing a contract takes longer than opening the doors by hand across three revisions, stop and rethink the interface.
2. Run the `.glb` check on an export from a scene from another source, with permission.
3. Choose test positions from the scene's own limits and drivers.
