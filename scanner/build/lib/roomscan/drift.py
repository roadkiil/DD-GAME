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


@dataclass
class DriftResult:
    drift: float | None  # in the closed solve's units
    end_start_offset: float
    path_length: float
    drift_pct_of_path: float | None
    note: str


def measure_drift(closed: Solve, open_: Solve | None) -> DriftResult:
    path = np.array([closed.centres[n] for n in closed.names])
    path_length = float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())
    end_start = float(np.linalg.norm(path[0] - path[-1]))

    def no_drift(note: str) -> DriftResult:
        return DriftResult(None, end_start, path_length, None, note)

    if open_ is None:
        return no_drift("drift not measured: the open solve was skipped or failed")
    open_names = set(open_.names)
    common = [n for n in closed.names if n in open_names]
    if len(common) < MIN_COMMON:
        return no_drift(
            f"drift not measured: only {len(common)} frames were placed by both solves "
            f"(at least {MIN_COMMON} are needed)"
        )

    head = common[: max(3, len(common) // 3)]
    try:
        s, R, t = fit_similarity(
            np.array([open_.centres[n] for n in head]), np.array([closed.centres[n] for n in head])
        )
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
    )
