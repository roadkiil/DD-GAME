"""Printed square markers: find them in the frames and locate them in 3D.

The markers are the scan's link to real-world size. Each is an ArUco code
(OpenCV dictionary DICT_4X4_50). A marker's four corners are detected in
every frame that shows it, then triangulated using the solved camera poses.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .sfm import Solve

MARKER_IDS = (0, 1, 2)
PAGE_MARKER_CM = 16.0


def _dictionary():
    return cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


@dataclass
class Marker:
    id: int
    corners: np.ndarray  # (4, 3), clockwise from the marker's top-left
    centre: np.ndarray  # (3,)
    edge: float  # mean length of the four edges
    n_frames: int  # how many frames it was triangulated from


def _triangulate(observations: list[tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
    """Linear triangulation from (normalised image point, 3x4 pose) pairs."""
    rows = []
    for xn, T in observations:
        rows.append(xn[0] * T[2] - T[0])
        rows.append(xn[1] * T[2] - T[1])
    v = np.linalg.svd(np.array(rows))[2][-1]
    return v[:3] / v[3]


def find_markers(
    solve: Solve, frames_dir: Path, min_frames: int = 3
) -> tuple[dict[int, Marker], dict[int, int]]:
    """Locate markers in the solve's own frame and units.

    Returns (found, seen). `seen` counts the placed frames each marker id was
    detected in, including ids left out of `found` for being seen too rarely
    to triangulate well.
    """
    detector = cv2.aruco.ArucoDetector(_dictionary())
    observations: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
    for name in solve.names:
        image = cv2.imread(str(Path(frames_dir) / name), cv2.IMREAD_GRAYSCALE)
        if image is None:
            continue
        corners, ids, _ = detector.detectMarkers(image)
        if ids is None:
            continue
        done = set()
        for quad, marker_id in zip(corners, ids.ravel()):
            marker_id = int(marker_id)
            if marker_id in done:  # the same code twice in one frame: keep the first
                continue
            done.add(marker_id)
            observations.setdefault(marker_id, []).append(
                (solve.normalize(quad.reshape(4, 2)), solve.cam_from_world[name])
            )

    seen = {marker_id: len(obs) for marker_id, obs in sorted(observations.items())}
    found: dict[int, Marker] = {}
    for marker_id, obs in sorted(observations.items()):
        if len(obs) < min_frames:
            continue
        corners3d = np.array([_triangulate([(xn[k], T) for xn, T in obs]) for k in range(4)])
        edges = [np.linalg.norm(corners3d[k] - corners3d[(k + 1) % 4]) for k in range(4)]
        found[marker_id] = Marker(
            id=marker_id,
            corners=corners3d,
            centre=corners3d.mean(axis=0),
            edge=float(np.mean(edges)),
            n_frames=len(obs),
        )
    return found, seen


def write_marker_pages(out_dir: Path, ids: tuple[int, ...] = MARKER_IDS, dpi: int = 300) -> list[Path]:
    """One printable A4-proportioned PNG per marker, with a 16 cm code."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    page_w, page_h = round(8.2677 * dpi), round(11.6929 * dpi)  # A4 in inches
    side = round(PAGE_MARKER_CM / 2.54 * dpi)
    pages = []
    for marker_id in ids:
        page = np.full((page_h, page_w), 255, np.uint8)
        x0, y0 = (page_w - side) // 2, (page_h - side) // 2
        page[y0 : y0 + side, x0 : x0 + side] = cv2.aruco.generateImageMarker(_dictionary(), marker_id, side)
        scale = dpi / 100
        for line, y in (
            (f"roomscan marker {marker_id}", y0 - round(1.2 * dpi)),
            ("print at 100% (no fit-to-page), then", y0 + side + round(0.9 * dpi)),
            ("measure this black edge with a ruler", y0 + side + round(1.4 * dpi)),
        ):
            (w, _), _ = cv2.getTextSize(line, cv2.FONT_HERSHEY_SIMPLEX, scale, round(2 * scale))
            cv2.putText(page, line, ((page_w - w) // 2, y), cv2.FONT_HERSHEY_SIMPLEX, scale, 0, round(2 * scale), cv2.LINE_AA)
        path = out_dir / f"marker_{marker_id}.png"
        cv2.imwrite(str(path), page)
        pages.append(path)
    return pages
