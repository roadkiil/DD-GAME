"""A folder of photos as the source of a scan, in place of a video."""

from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import numpy as np

from .frames import MIN_FRAMES, FrameSet, VideoError, _write_jpeg
from .sfm import make_pairs

PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png"}
HEIC_SUFFIXES = {".heic", ".heif"}
# Up to this many photos, every photo is compared with every other. Above
# it that is too slow, and photos are compared with their neighbours in
# name order, which is the order a phone numbers them in.
MAX_ALL_PAIRS = 80


def photo_pairs(n: int) -> list[tuple[int, int]]:
    """Which photos to compare with which."""
    if n <= MAX_ALL_PAIRS:
        return [(i, j) for i in range(n) for j in range(i + 1, n)]
    return make_pairs(n, loop=False)


def import_photos(folder: Path, out_dir: Path, max_side: int = 1600) -> FrameSet:
    """Copy a folder's photos into out_dir as numbered JPEG frames, in name order.

    Raises VideoError, with a one-line message, when the folder cannot be
    used: too few photos, one that cannot be read, or photos of mixed sizes
    (the scan assumes one camera held one way).
    """
    folder, out_dir = Path(folder), Path(out_dir)
    if not folder.is_dir():
        raise VideoError(f"photo folder not found: {folder}")
    files = sorted((p for p in folder.iterdir() if p.is_file()), key=lambda p: (p.name.lower(), p.name))
    paths = [p for p in files if p.suffix.lower() in PHOTO_SUFFIXES]
    heic = sum(1 for p in files if p.suffix.lower() in HEIC_SUFFIXES)
    if len(paths) < MIN_FRAMES:
        skipped = (
            f" ({heic} HEIC photos were skipped: HEIC is not supported, export them as JPEG)" if heic else ""
        )
        raise VideoError(
            f"{folder.name} holds {len(paths)} JPEG or PNG photos; at least {MIN_FRAMES} are needed{skipped}"
        )

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    names: list[str] = []
    size: tuple[int, int] | None = None
    try:
        for path in paths:
            try:
                data = np.fromfile(str(path), dtype=np.uint8)
            except OSError:
                data = np.zeros(0, np.uint8)
            image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
            if image is None:
                raise VideoError(f"could not read {path.name} as a photo")
            h, w = image.shape[:2]
            if max(h, w) > max_side:
                k = max_side / max(h, w)
                image = cv2.resize(image, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)
            this = (image.shape[1], image.shape[0])
            if size is None:
                size = this
            elif this != size:
                raise VideoError(
                    f"the photos are not all the same size and orientation: {paths[0].name} is "
                    f"{size[0]}x{size[1]} but {path.name} is {this[0]}x{this[1]}"
                )
            name = f"{len(names):06d}.jpg"
            _write_jpeg(out_dir / name, image)
            names.append(name)
    except VideoError:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return FrameSet(dir=out_dir, names=names, candidates=len(names), dropped_blurry=0, video_fps=0.0, size=size)
