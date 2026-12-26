"""The scan pipeline: video in, a folder of outputs out."""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from . import coverage as coverage_mod
from . import drift as drift_mod
from . import frames as frames_mod
from . import markers as markers_mod
from . import photos as photos_mod
from . import ply, report, scale as scale_mod, sfm, viewer
from .geometry import rotation_to_z_up

# Everything a scan writes into its output folder. A rerun replaces these and
# leaves any other file in the folder alone.
OWNED = ("room.ply", "report.json", "report.txt", "viewer.html", "colmap", "_work")


@dataclass
class ScanOptions:
    video: Path
    out: Path
    dists: dict[tuple[int, int], float] = field(default_factory=dict)
    edge_cm: float | None = None
    fps: float = 3.0
    max_frames: int = 400
    max_side: int = 1600
    skip_drift: bool = False
    focal_factor: float = sfm.FOCAL_FACTOR


def _output_frame(closed: sfm.Solve, factor: float | None) -> tuple[float, np.ndarray, np.ndarray]:
    """Similarity taking COLMAP's frame to the output frame.

    Z is up, +X is the horizontal direction the first frame looks, the origin
    is the middle of the camera path, and units are centimetres when the
    scale is known.
    """
    s = factor if factor is not None else 1.0
    R_up = rotation_to_z_up(closed.up_direction())
    forward = R_up @ closed.cam_from_world[closed.names[0]][2, :3]
    yaw = np.arctan2(forward[1], forward[0])
    c, si = np.cos(-yaw), np.sin(-yaw)
    R = np.array([[c, -si, 0.0], [si, c, 0.0], [0.0, 0.0, 1.0]]) @ R_up
    centre = np.mean([closed.centres[n] for n in closed.names], axis=0)
    return s, R, -s * R @ centre


def write_reports(out: Path, rep: dict) -> None:
    """Write report.json and report.txt. UTF-8 always: a file name can hold any character."""
    (out / "report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    (out / "report.txt").write_text(report.render_text(rep), encoding="utf-8")


def run_scan(opts: ScanOptions, log: Callable[[str], None] = print, _precomputed=None) -> dict:
    """Run the whole scan and return the report.

    `opts.video` is a video file, or a folder of photos.

    Raises frames.VideoError when the video or photos cannot be used. A failed
    reconstruction does not raise: it returns a report with status "failed"
    and leaves only that report in the output folder.

    `_precomputed` is for tests: an object with `frames`, `closed` and `open`
    already computed, so the slow solve is not repeated.
    """
    out = Path(opts.out)
    video = Path(opts.video)
    options = {
        "fps": opts.fps, "max_frames": opts.max_frames, "max_side": opts.max_side,
        "skip_drift": opts.skip_drift, "focal_factor": opts.focal_factor,
    }
    common = dict(video_name=video.name, options=options, dists=opts.dists, edge_cm=opts.edge_cm)
    started = time.time()

    if _precomputed is None and not video.exists():
        raise frames_mod.VideoError(f"video not found: {video}")
    from_photos = _precomputed is None and video.is_dir()
    out.mkdir(parents=True, exist_ok=True)
    for name in OWNED:
        target = out / name
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
    work = out / "_work"
    images = out / "colmap" / "images"

    def fail(message: str, frame_set) -> dict:
        for name in ("colmap", "_work"):
            shutil.rmtree(out / name, ignore_errors=True)
        rep = report.failure_report(frame_set=frame_set, message=message, **common)
        write_reports(out, rep)
        return rep

    # 1. frames
    if _precomputed is not None:
        frame_set = _precomputed.frames
        shutil.copytree(frame_set.dir, images)
    else:
        log(f"[1/6] Reading {'photos' if from_photos else 'frames'} from {video.name} ...")
        try:
            if from_photos:
                frame_set = photos_mod.import_photos(video, images, max_side=opts.max_side)
            else:
                frame_set = frames_mod.extract_frames(
                    video, images, fps=opts.fps, max_frames=opts.max_frames, max_side=opts.max_side
                )
        except frames_mod.VideoError:
            shutil.rmtree(out / "colmap", ignore_errors=True)
            if not any(out.iterdir()):
                out.rmdir()
            raise
        log(f"      {len(frame_set.names)} frames kept, {frame_set.dropped_blurry} dropped as blurry")

    # 2. the closed solve: the scan itself
    if _precomputed is not None:
        closed = _precomputed.closed
    else:
        log(f"[2/6] Solving camera positions for {len(frame_set.names)} frames (the slow part) ...")
        try:
            if from_photos:
                closed = sfm.solve(
                    frame_set, work / "closed", loop=False, focal_factor=opts.focal_factor,
                    pairs=photos_mod.photo_pairs(len(frame_set.names)),
                )
            else:
                closed = sfm.solve(frame_set, work / "closed", loop=True, focal_factor=opts.focal_factor)
        except sfm.ReconstructionFailed as exc:
            return fail(str(exc), frame_set)
        log(f"      placed {len(closed.names)} of {len(frame_set.names)} frames, {len(closed.points):,} points")

    # 3. markers and scale
    log("[3/6] Looking for markers ...")
    try:
        found, seen = markers_mod.find_markers(closed, images)
    except markers_mod.FrameReadError as exc:
        return fail(str(exc), frame_set)
    scale = scale_mod.compute_scale(found, seen, opts.dists, opts.edge_cm)
    log(f"      markers located: {sorted(found) or 'none'}; scale: {scale.status}")

    # 4. the open solve: drift
    open_solve = None
    if from_photos:
        drift = drift_mod.measure_drift(closed, None)
        drift.note = "drift not measured: photos have no walk to compare"
    elif opts.skip_drift:
        drift = drift_mod.measure_drift(closed, None)
        drift.note = "drift not measured: the second solve was skipped (--skip-drift)"
    else:
        if _precomputed is not None:
            open_solve = _precomputed.open
        else:
            log("[4/6] Solving again with the loop left open, to measure drift ...")
            try:
                open_solve = sfm.solve(frame_set, work / "open", loop=False, focal_factor=opts.focal_factor)
            except sfm.ReconstructionFailed:
                open_solve = None
        drift = drift_mod.measure_drift(closed, open_solve)

    # 5. output frame and coverage
    log("[5/6] Measuring coverage ...")
    transform = _output_frame(closed, scale.factor)
    scan = closed.transformed(*transform)
    cov = coverage_mod.measure_coverage(scan)

    # 6. outputs
    log("[6/6] Writing outputs ...")
    units = "cm" if scale.factor is not None else "arbitrary"
    ply.write_ply(out / "room.ply", scan.points, scan.colors)
    s, R, t = transform
    viewer.write_viewer(
        out / "viewer.html",
        scan.points,
        scan.colors,
        np.array([scan.centres[n] for n in scan.names]),
        {i: s * R @ m.centre + t for i, m in found.items()},
        units,
    )
    shutil.copytree(closed.model_dir, out / "colmap" / "sparse" / "0")
    rep = report.build_report(
        frame_set=frame_set, closed=closed, scale=scale, drift=drift, coverage=cov, transform=transform, **common
    )
    rep["seconds"] = round(time.time() - started, 1)
    write_reports(out, rep)
    shutil.rmtree(work, ignore_errors=True)
    return rep
