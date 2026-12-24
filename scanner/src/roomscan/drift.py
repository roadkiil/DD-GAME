"""Drift: how far the camera path wanders when the loop is not allowed to close.

A normal ("closed") solve matches the end of the video to its start and
snaps the loop shut, which hides accumulated error. The "open" solve only
matches frames near each other in time, so the error stays. Lining the two
solves up over the first third of the walk and comparing where each puts the
last frame gives an honest drift figure.

The separate end-to-start offset is a different thing: how closely the
person filming actually returned to where they started.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .geometry import apply_similarity, fit_similarity
from .sfm import Solve

MIN_COMMON = 9
# A closed loop shares hundreds of points between its start and end. Fewer
# than this and the loop did not really close.
MIN_LOOP_LINKS = 20


@dataclass
class DriftResult:
    drift: float | None  # in the closed solve's units
    end_start_offset: float
    path_length: float
    drift_pct_of_path: float | None
    note: str
    # False when the solver did not place the video's own first or last frame,
    # so the "end-to-start" offset is between the first and last placed frames.
    ends_placed: bool = True


def _pose_points(solve: Solve, names: list[str]) -> np.ndarray:
    """Camera centres plus three points a fixed step along each camera's axes.

    Lining solves up on centres alone leaves the roll free when the walk
    starts in a straight line. The cameras' orientations pin it down. The
    step is a fraction of the path covered, so it scales with the solve.
    """
    centres = np.array([solve.centres[n] for n in names])
    step = max(float(np.linalg.norm(np.diff(centres, axis=0), axis=1).sum()) / 2, 1e-9)
    pts = [centres]
    for axis in range(3):
        pts.append(centres + step * np.array([solve.cam_from_world[n][axis, :3] for n in names]))
    return np.concatenate(pts)


def measure_drift(closed: Solve, open_: Solve | None) -> DriftResult:
    path = np.array([closed.centres[n] for n in closed.names])
    path_length = float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())
    end_start = float(np.linalg.norm(path[0] - path[-1]))

    ends_placed = bool(
        closed.names and closed.names[0] == closed.all_names[0] and closed.names[-1] == closed.all_names[-1]
    )

    def no_drift(note: str) -> DriftResult:
        return DriftResult(None, end_start, path_length, None, note, ends_placed)

    if open_ is None:
        return no_drift("drift not measured: the open solve was skipped or failed")
    if closed.loop_links is not None and closed.loop_links < MIN_LOOP_LINKS:
        return no_drift(
            "drift not measured: the loop did not close (the end of the video does not show the same "
            "view as the start), so there is nothing to compare an open solve against"
        )
    open_names = set(open_.names)
    common = [n for n in closed.names if n in open_names]
    if len(common) < MIN_COMMON:
        return no_drift(
            f"drift not measured: only {len(common)} frames were placed by both solves "
            f"(at least {MIN_COMMON} are needed)"
        )

    head = common[: max(3, len(common) // 3)]
    try:
        s, R, t = fit_similarity(_pose_points(open_, head), _pose_points(closed, head))
    except (ValueError, np.linalg.LinAlgError):
        return no_drift("drift not measured: the two solves could not be lined up")
    last = common[-1]
    drift = float(np.linalg.norm(apply_similarity(open_.centres[last], s, R, t) - closed.centres[last]))
    return DriftResult(
        drift=drift,
        end_start_offset=end_start,
        path_length=path_length,
        drift_pct_of_path=drift / path_length * 100 if path_length > 0 else None,
        note=f"compared over {len(common)} frames placed by both solves, lined up on the first {len(head)}",
        ends_placed=ends_placed,
    )
