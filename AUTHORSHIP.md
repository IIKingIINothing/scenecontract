# Who did what

| Part | Made by |
|---|---|
| `original_v1/`, `examples/cabinet.py`, `examples/contract.json`, `tests/test_v1_contract.py`, and the scoring functions copied into `scenecontract/v1.py` | OpenAI Codex, at Christian Lunsford's request |
| Everything else: the checker, examples, images, tests, experiments and text | Claude (Anthropic), at Christian Lunsford's request |
| Independent review that found a false failure in the `.glb` check and prompted the cost and three track tests | ChatGPT (OpenAI). None of its code is included |
| Goals, direction and release decisions | Christian Lunsford |

The rename to SceneContract changed one import in the prototype's test file. `original_v1/` is unchanged.

The history was assembled on December 30, 2026 from the saved working versions of that day. Commits marked with a co-author were written by AI.

The export check was prompted by public issue reports 2588 and 2750 in KhronosGroup/glTF-Blender-IO. Their text was read. Their files were not used. No client scenes or downloaded assets are included.
