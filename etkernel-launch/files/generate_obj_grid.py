#!/usr/bin/env python3
"""Generate a triangulated OBJ fixture for bounded mesh tests."""

import argparse
import pathlib


MAX_TRIANGLES = 5457
COLUMNS = 51


def generate(triangles):
    if not 1 <= triangles <= MAX_TRIANGLES:
        raise ValueError(f"triangle count must be between 1 and {MAX_TRIANGLES}")
    rows = (triangles + 2 * COLUMNS - 1) // (2 * COLUMNS)
    lines = ["# Generated triangulated terrain"]
    for y in range(rows + 1):
        for x in range(COLUMNS + 1):
            height = min(x, COLUMNS - x, y, rows - y) // 6
            lines.append(f"v {4 * x} {4 * y} {height}")
    remaining = triangles
    for y in range(rows):
        for x in range(COLUMNS):
            a = y * (COLUMNS + 1) + x + 1
            b, c, d = a + 1, a + COLUMNS + 1, a + COLUMNS + 2
            if remaining:
                lines.append(f"f {a} {b} {d}")
                remaining -= 1
            if remaining:
                lines.append(f"f {a} {d} {c}")
                remaining -= 1
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("triangles", type=int)
    parser.add_argument("output", type=pathlib.Path)
    args = parser.parse_args()
    try:
        content = generate(args.triangles)
    except ValueError as exc:
        parser.error(str(exc))
    with args.output.open("x", encoding="ascii", newline="\n") as output:
        output.write(content)


if __name__ == "__main__":
    main()
