"""Turn a walkthrough video into a set of sharp, well-spaced frames."""

from __future__ import annotations

import math
import shutil
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

MIN_FRAMES = 10


class VideoError(Exception):
    """The video could not be used. The message is one line, fit to show a user."""


@dataclass
class FrameSet:
    dir: Path
    names: list[str]
    candidates: int
    dropped_blurry: int
    video_fps: float
    size: tuple[int, int]


def _write_jpeg(path: Path, frame: np.ndarray) -> None:
    """Save a frame, and fail loudly if it could not be saved.

    Encoding in memory and writing the bytes ourselves works for folder names
    with non-English letters on Windows, where cv2.imwrite silently fails.
    """
    ok, data = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise VideoError(f"could not encode a frame for {path.name}")
    try:
        data.tofile(str(path))
    except OSError as exc:
        raise VideoError(f"could not write frames into {path.parent}: {exc}") from None


def _sharpness(frame: np.ndarray) -> float:
    return float(cv2.Laplacian(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())


def extract_frames(
    video: Path,
    out_dir: Path,
    fps: float = 3.0,
    max_frames: int = 400,
    max_side: int = 1600,
    blur_ratio: float = 0.3,
) -> FrameSet:
    """Keep the sharpest frame from each 1/fps-second window of the video.

    If that is more than max_frames, neighbouring windows are merged until it
    fits. Frames much blurrier than the rest are then dropped and counted.
    """
    video, out_dir = Path(video), Path(out_dir)
    if not video.is_file():
        raise VideoError(f"video not found: {video}")
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise VideoError(f"could not open {video.name} as a video")
    video_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    if not math.isfinite(video_fps) or video_fps <= 0:
        video_fps = 30.0

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    best: dict[int, float] = {}  # window index -> sharpness of the frame saved for it
    size = (0, 0)
    index = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        h, w = frame.shape[:2]
        if max(h, w) > max_side:
            k = max_side / max(h, w)
            frame = cv2.resize(frame, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)
        size = (frame.shape[1], frame.shape[0])
        window = int(index / video_fps * fps + 1e-9)
        sharp = _sharpness(frame)
        if sharp > best.get(window, -1.0):
            best[window] = sharp
            _write_jpeg(out_dir / f"w{window:07d}.jpg", frame)
        index += 1
    cap.release()

    # merge neighbouring windows until the count fits under max_frames
    group = max(1, math.ceil(len(best) / max_frames))
    kept: dict[int, int] = {}
    for window in sorted(best):
        g = window // group
        if g not in kept or best[window] > best[kept[g]]:
            kept[g] = window
    candidates = sorted(kept.values())

    median = float(np.median([best[w] for w in candidates])) if candidates else 0.0
    sharp_enough = [w for w in candidates if best[w] >= blur_ratio * median]

    names = []
    keep = set(sharp_enough)
    for window in sorted(best):
        path = out_dir / f"w{window:07d}.jpg"
        if window in keep:
            name = f"{len(names):06d}.jpg"
            path.rename(out_dir / name)
            names.append(name)
        else:
            path.unlink()

    if len(names) < MIN_FRAMES:
        shutil.rmtree(out_dir)
        raise VideoError(
            f"{video.name} gave only {len(names)} usable frames; at least {MIN_FRAMES} are needed"
        )
    return FrameSet(
        dir=out_dir,
        names=names,
        candidates=len(candidates),
        dropped_blurry=len(candidates) - len(sharp_enough),
        video_fps=video_fps,
        size=size,
    )
