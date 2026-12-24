"""Coverage: which parts of the room are missing from the scan, and why.

Two different problems are kept apart because they have different fixes:

* not filmed: the camera never pointed that way. Fix: film it.
* few points: the camera did look, but the surface gave almost nothing to
  track (a plain painted wall, glass). Filming it again will not help.

Directions are measured from the middle of the camera path. The sphere of
directions is cut into equal-angle patches; azimuth 0 is the way the first
frame was looking and increases clockwise seen from above. The solve must
already be Z-up.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from .sfm import Solve

MIN_POINTS_FOR_RANGE = 5


@dataclass
class Bin:
    index: tuple[int, int]  # (azimuth index, elevation index)
    azimuth_deg: float  # patch centre
    elevation_deg: float  # patch centre
    label: str
    points: int
    frames_seeing: int
    centre: list[float]  # estimated surface point for this patch, in the solve's frame


@dataclass
class CoverageResult:
    not_filmed: list[Bin]
    few_points: list[Bin]
    n_bins: int
    filmed_fraction: float  # share of all directions that were filmed
    bins: list[Bin] = field(default_factory=list)


def describe(azimuth_deg: float, elevation_deg: float) -> str:
    az = azimuth_deg % 360
    if az >= 315 or az < 45:
        side = "straight ahead of the starting view"
    elif az < 135:
        side = "to the right of the starting view"
    elif az < 225:
        side = "behind the starting view"
    else:
        side = "to the left of the starting view"
    if elevation_deg > 45:
        height = "ceiling"
    elif elevation_deg > 15:
        height = "high up"
    elif elevation_deg >= -15:
        height = "at eye level"
    elif elevation_deg >= -45:
        height = "low down"
    else:
        height = "floor"
    return f"{side}, {height}"


def summarise(bins: list[Bin]) -> list[str]:
    """Group patches by their plain-language label, biggest groups first.

    A height that is missing on all four sides (typically floor and ceiling,
    which a level camera never sees) becomes one line instead of four.
    """
    counts = Counter(b.label for b in bins)
    by_height: dict[str, dict[str, int]] = {}
    for label, n in counts.items():
        side, height = label.rsplit(", ", 1)
        by_height.setdefault(height, {})[side] = n
    merged: dict[str, int] = {}
    for height, sides in by_height.items():
        if len(sides) == 4:
            merged[f"{height}, in every direction"] = sum(sides.values())
        else:
            for side, n in sides.items():
                merged[f"{side}, {height}"] = n
    return [
        f"{label} ({n} patch{'es' if n != 1 else ''})"
        for label, n in sorted(merged.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def _reference(solve: Solve) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Origin (middle of the camera path), forward and right unit vectors."""
    origin = np.mean([solve.centres[n] for n in solve.names], axis=0)
    forward = solve.cam_from_world[solve.names[0]][2, :3].copy()
    forward[2] = 0.0
    if np.linalg.norm(forward) < 1e-6:  # the first frame looked straight up or down
        forward = np.array([1.0, 0.0, 0.0])
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, [0.0, 0.0, 1.0])
    return origin, forward, right


def _angles(solve: Solve, world: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Azimuth and elevation in degrees, and range, of world points."""
    origin, forward, right = _reference(solve)
    d = np.asarray(world, dtype=float).reshape(-1, 3) - origin
    rng = np.linalg.norm(d, axis=1)
    safe = np.where(rng > 0, rng, 1.0)
    az = np.degrees(np.arctan2(d @ right, d @ forward)) % 360
    el = np.degrees(np.arcsin(np.clip(d[:, 2] / safe, -1, 1)))
    return az, el, rng


def _indices(az: np.ndarray, el: np.ndarray, az_bins: int, el_bins: int) -> tuple[np.ndarray, np.ndarray]:
    az_width, el_width = 360.0 / az_bins, 180.0 / el_bins
    ai = np.floor(((az + az_width / 2) % 360) / az_width).astype(int) % az_bins
    ei = np.clip(np.floor((el + 90.0) / el_width).astype(int), 0, el_bins - 1)
    return ai, ei


def bin_for_direction(solve: Solve, world_point: np.ndarray, az_bins: int = 24, el_bins: int = 12) -> tuple[int, int]:
    az, el, _ = _angles(solve, world_point)
    ai, ei = _indices(az, el, az_bins, el_bins)
    return int(ai[0]), int(ei[0])


def measure_coverage(
    solve: Solve,
    az_bins: int = 24,
    el_bins: int = 12,
    min_frames: int = 3,
    sparse_ratio: float = 0.1,
) -> CoverageResult:
    origin, forward, right = _reference(solve)
    up = np.array([0.0, 0.0, 1.0])
    az_width, el_width = 360.0 / az_bins, 180.0 / el_bins

    counts = np.zeros((az_bins, el_bins), dtype=int)
    ranges: dict[tuple[int, int], list[float]] = {}
    typical_range = 1.0
    if len(solve.points):
        az, el, rng = _angles(solve, solve.points)
        ai, ei = _indices(az, el, az_bins, el_bins)
        np.add.at(counts, (ai, ei), 1)
        for a, e, r in zip(ai, ei, rng):
            ranges.setdefault((int(a), int(e)), []).append(float(r))
        typical_range = float(np.median(rng))

    index_list, centres, solid = [], [], []
    for a in range(az_bins):
        for e in range(el_bins):
            az_c, el_c = np.radians(a * az_width), np.radians(-90 + (e + 0.5) * el_width)
            direction = np.cos(el_c) * (np.cos(az_c) * forward + np.sin(az_c) * right) + np.sin(el_c) * up
            r = np.median(ranges[(a, e)]) if counts[a, e] >= MIN_POINTS_FOR_RANGE else typical_range
            index_list.append((a, e))
            centres.append(origin + r * direction)
            el0, el1 = np.radians(-90 + e * el_width), np.radians(-90 + (e + 1) * el_width)
            solid.append(np.radians(az_width) * (np.sin(el1) - np.sin(el0)))
    centres, solid = np.array(centres), np.array(solid)

    seeing = np.zeros(len(centres), dtype=int)
    if len(solve.points):  # with no points at all, nothing counts as filmed
        for name in solve.names:
            px, depth = solve.project(centres, name)
            with np.errstate(invalid="ignore"):
                seeing += (
                    (depth > 0)
                    & (px[:, 0] >= 0) & (px[:, 0] <= solve.width)
                    & (px[:, 1] >= 0) & (px[:, 1] <= solve.height)
                )

    n_points = np.array([counts[i] for i in index_list])
    filmed = (seeing >= min_frames) | (n_points >= MIN_POINTS_FOR_RANGE)
    density = n_points / solid
    typical_density = float(np.median(density[filmed])) if filmed.any() else 0.0
    sparse = filmed & (density < sparse_ratio * typical_density)

    bins = [
        Bin(
            index=index,
            azimuth_deg=index[0] * az_width,
            elevation_deg=-90 + (index[1] + 0.5) * el_width,
            label=describe(index[0] * az_width, -90 + (index[1] + 0.5) * el_width),
            points=int(n_points[k]),
            frames_seeing=int(seeing[k]),
            centre=[float(v) for v in centres[k]],
        )
        for k, index in enumerate(index_list)
    ]
    return CoverageResult(
        not_filmed=[b for k, b in enumerate(bins) if not filmed[k]],
        few_points=[b for k, b in enumerate(bins) if sparse[k]],
        n_bins=len(bins),
        filmed_fraction=float(solid[filmed].sum() / solid.sum()),
        bins=bins,
    )
