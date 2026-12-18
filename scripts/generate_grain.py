#!/usr/bin/env python3
"""
Deterministic procedural generator for assets/grain.png.

Generates a 256x256 RGBA PNG tile with constant pure-white RGB (255, 255, 255)
and independent discrete-uniform alpha noise in [0, 24] using a fixed seed.
Original project asset planned for release under the MIT License.
"""

import hashlib
import random
from pathlib import Path
from PIL import Image

SEED = 20261218
WIDTH = 256
HEIGHT = 256
ALPHA_MIN = 0
ALPHA_MAX = 24

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = REPO_ROOT / "assets" / "grain.png"


def generate_grain(out_path: Path = OUT_PATH, seed: int = SEED) -> str:
    rng = random.Random(seed)
    buf = bytearray(WIDTH * HEIGHT * 4)
    idx = 0
    for _ in range(WIDTH * HEIGHT):
        buf[idx] = 255
        buf[idx + 1] = 255
        buf[idx + 2] = 255
        buf[idx + 3] = rng.randint(ALPHA_MIN, ALPHA_MAX)
        idx += 4

    img = Image.frombytes("RGBA", (WIDTH, HEIGHT), bytes(buf))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG", optimize=True)
    return hashlib.sha256(out_path.read_bytes()).hexdigest()


if __name__ == "__main__":
    digest = generate_grain()
    print(f"Generated {OUT_PATH} ({OUT_PATH.stat().st_size} bytes) SHA-256={digest}")
