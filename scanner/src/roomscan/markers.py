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


class FrameReadError(RuntimeError):
    """A frame the solver placed could not be read back from disk."""


@dataclass
class Marker:
    id: int
    corners: np.ndarray  # (4, 3), clockwise from the marker's top-left
    centre: np.ndarray  # (3,)
    edge: float  # mean length of the four edges
    n_frames: int  # how many frames agree on where it is (it was located from these)
    n_outliers: int = 0  # frames whose detection disagreed and was ignored
    residual_px: float = 0.0  # RMS distance, in pixels, between the fit and the agreeing detections


def _read_gray(path: Path) -> np.ndarray:
    """Read an image as greyscale. Raises FrameReadError if it cannot be read.

    Decoding from bytes we read ourselves works for folder names with
    non-English letters on Windows, where cv2.imread silently returns nothing.
    """
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        data = np.zeros(0, np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE) if data.size else None
    if image is None:
        raise FrameReadError(f"could not read frame {Path(path).name} back from {Path(path).parent}")
    return image


def _triangulate(observations: list[tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
    """Linear triangulation from (normalised image point, 3x4 pose) pairs."""
    rows = []
    for xn, T in observations:
        rows.append(xn[0] * T[2] - T[0])
        rows.append(xn[1] * T[2] - T[1])
    v = np.linalg.svd(np.array(rows))[2][-1]
    return v[:3] / v[3] if abs(v[3]) > 1e-12 else np.full(3, np.nan)


def _corners_from(obs: list[dict]) -> np.ndarray:
    return np.array([_triangulate([(o["xn"][k], o["T"]) for o in obs]) for k in range(4)])


def _errors_px(solve: Solve, corners3d: np.ndarray, obs: list[dict]) -> np.ndarray:
    """For each observation, the mean pixel distance from its four detected
    corners to where the fitted marker lands in that frame."""
    out = np.full(len(obs), np.inf)
    if not np.isfinite(corners3d).all():
        return out
    for i, o in enumerate(obs):
        px, depth = solve.project(corners3d, o["name"])
        if (depth > 0).all():
            out[i] = float(np.linalg.norm(px - o["px"], axis=1).mean())
    return out


def _locate(solve: Solve, obs: list[dict], min_frames: int, threshold_px: float):
    """Find the marker position most frames agree on (RANSAC over frame pairs).

    One false detection, fed into a plain least-squares fit, can move a marker
    by more than a metre. So: fit from two frames at a time, count how many
    frames agree with each fit, keep the best, and refit on the frames that
    agree. Returns (corners, inlier mask, rms px) or None.
    """
    n = len(obs)
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    if len(pairs) > 300:
        rng = np.random.default_rng(0)
        pairs = [pairs[k] for k in rng.choice(len(pairs), 300, replace=False)]
    best = None
    for i, j in pairs:
        errors = _errors_px(solve, _corners_from([obs[i], obs[j]]), obs)
        inliers = errors < threshold_px
        score = (int(inliers.sum()), -float(errors[inliers].sum()) if inliers.any() else 0.0)
        if best is None or score > best[0]:
            best = (score, inliers)
    if best is None or best[0][0] < min_frames:
        return None
    inliers = best[1]
    for _ in range(3):  # refit on the agreeing frames, then let the set settle
        corners3d = _corners_from([o for o, keep in zip(obs, inliers) if keep])
        errors = _errors_px(solve, corners3d, obs)
        again = errors < threshold_px
        if again.sum() < min_frames:
            return None
        if (again == inliers).all():
            break
        inliers = again
    corners3d = _corners_from([o for o, keep in zip(obs, inliers) if keep])
    errors = _errors_px(solve, corners3d, obs)
    return corners3d, inliers, float(np.sqrt(np.mean(errors[inliers] ** 2)))


def find_markers(
    solve: Solve, frames_dir: Path, min_frames: int = 3
) -> tuple[dict[int, Marker], dict[int, int]]:
    """Locate markers in the solve's own frame and units.

    Returns (found, seen). `seen` counts the placed frames each marker id was
    detected in, including ids left out of `found` because too few frames
    agreed on where the marker is.
    """
    detector = cv2.aruco.ArucoDetector(_dictionary())
    threshold_px = max(3.0, 0.004 * max(solve.width, solve.height))
    observations: dict[int, list[dict]] = {}
    for name in solve.names:
        image = _read_gray(Path(frames_dir) / name)
        corners, ids, _ = detector.detectMarkers(image)
        if ids is None:
            continue
        id_list = [int(i) for i in ids.ravel()]
        for quad, marker_id in zip(corners, id_list):
            if id_list.count(marker_id) > 1:  # the same code twice in one frame: which is real?
                continue
            px = quad.reshape(4, 2).astype(float)
            observations.setdefault(marker_id, []).append(
                {"name": name, "px": px, "xn": solve.normalize(px), "T": solve.cam_from_world[name]}
            )

    seen = {marker_id: len(obs) for marker_id, obs in sorted(observations.items())}
    found: dict[int, Marker] = {}
    for marker_id, obs in sorted(observations.items()):
        if len(obs) < min_frames:
            continue
        located = _locate(solve, obs, min_frames, threshold_px)
        if located is None:
            continue
        corners3d, inliers, rms = located
        edges = [np.linalg.norm(corners3d[k] - corners3d[(k + 1) % 4]) for k in range(4)]
        found[marker_id] = Marker(
            id=marker_id,
            corners=corners3d,
            centre=corners3d.mean(axis=0),
            edge=float(np.mean(edges)),
            n_frames=int(inliers.sum()),
            n_outliers=int((~inliers).sum()),
            residual_px=rms,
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
