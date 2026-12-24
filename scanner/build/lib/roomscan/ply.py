"""Coloured point clouds as binary PLY, the format Blender imports directly."""

from __future__ import annotations

from pathlib import Path

import numpy as np

_DTYPE = np.dtype(
    [("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("red", "u1"), ("green", "u1"), ("blue", "u1")]
)


def write_ply(path: Path, xyz: np.ndarray, rgb: np.ndarray) -> None:
    xyz = np.asarray(xyz, dtype=np.float32).reshape(-1, 3)
    rgb = np.asarray(rgb, dtype=np.uint8).reshape(-1, 3)
    if len(xyz) != len(rgb):
        raise ValueError("write_ply: xyz and rgb must have the same number of rows")
    data = np.empty(len(xyz), dtype=_DTYPE)
    data["x"], data["y"], data["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    data["red"], data["green"], data["blue"] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        "comment written by roomscan\n"
        f"element vertex {len(xyz)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\n"
        "end_header\n"
    )
    with open(path, "wb") as f:
        f.write(header.encode("ascii"))
        f.write(data.tobytes())


def read_ply(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Read a PLY written by write_ply. Returns (xyz float32, rgb uint8)."""
    raw = Path(path).read_bytes()
    end = raw.index(b"end_header\n") + len(b"end_header\n")
    count = 0
    for line in raw[:end].decode("ascii").splitlines():
        if line.startswith("element vertex"):
            count = int(line.split()[2])
    data = np.frombuffer(raw, dtype=_DTYPE, count=count, offset=end)
    xyz = np.stack([data["x"], data["y"], data["z"]], axis=1) if count else np.zeros((0, 3), np.float32)
    rgb = np.stack([data["red"], data["green"], data["blue"]], axis=1) if count else np.zeros((0, 3), np.uint8)
    return xyz, rgb
