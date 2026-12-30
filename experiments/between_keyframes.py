"""How much of the worst drift between two keyframes does the halfway point see? No Blender needed.

Usage: python experiments/between_keyframes.py
A control turns under a parent that also turns, about random axes and pivots. A follower is baked:
exact at both keyframes, interpolated between them. 400 random cases for each largest turn.
"""
import math
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenecontract.delivery import _join, _matrix, _slerp  # noqa: E402

ONE = (1, 1, 1)
CORNERS = ((0, 0, 0), (.2, 0, 0), (0, .2, 0), (0, 0, .2))


def turn(degrees, axis):
    q = [0, 0, 0, math.cos(math.radians(degrees) / 2)]
    q[axis] = math.sin(math.radians(degrees) / 2)
    return q


def product(a, b):
    (x, y, z, w), (i, j, k, r) = a, b
    return [w * i + x * r + y * k - z * j, w * j - x * k + y * r + z * i,
            w * k + x * j - y * i + z * r, w * r - x * i - y * j - z * k]


def place(m, p):
    return [sum(m[r][c] * p[c] for c in range(3)) + m[r][3] for r in range(3)]


rng = random.Random(1)
for step in (2, 5, 15, 45, 90):
    shares = []
    for _ in range(400):
        ax, ay = rng.sample(range(3), 2)
        a0, b0 = rng.uniform(0, 90), rng.uniform(0, 90)
        a1, b1 = a0 + rng.uniform(-step, step), b0 + rng.uniform(-step, step)
        offset, pivot = ([rng.uniform(-1, 1) for _ in range(3)] for _ in range(2))
        first, last = (product(turn(a, ax), turn(b, ay)) for a, b in ((a0, b0), (a1, b1)))

        def control(u):
            outer = _matrix((0, 0, 0), _slerp(turn(a0, ax), turn(a1, ax), u), ONE)
            return _join(outer, _matrix(pivot, _slerp(turn(b0, ay), turn(b1, ay), u), ONE))
        p, q = place(control(0), offset), place(control(1), offset)

        def drift(u):
            baked = _matrix([x + (y - x) * u for x, y in zip(p, q)], _slerp(first, last, u), ONE)
            return max(math.dist(place(baked, c), place(control(u), [o + x for o, x in zip(offset, c)]))
                       for c in CORNERS)
        peak = max(drift(i / 64) for i in range(65))
        shares.append(drift(.5) / peak if peak > 1e-7 else 1)
    print(f"turns up to {step:>2} degrees between keyframes: halfway sees at least "
          f"{100 * min(shares):.1f} percent of the peak")
