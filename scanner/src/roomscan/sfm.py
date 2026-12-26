"""Camera solve: where was the camera for each frame, and where are the points.

COLMAP (through pycolmap) does the work, on CPU. The one decision made here
is which frames are allowed to be matched to which:

* a "closed" solve lets the start and end of the video match each other,
  so a loop snaps shut. This is the solve the scan is built from.
* an "open" solve only matches frames that are close in time. Any error
  accumulated along the walk stays visible, which is how drift is measured.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .frames import FrameSet

MIN_REGISTERED = 5
LOOP_SPAN = 10  # how many frames at each end of the video may be matched to close the loop
# Starting guess for the lens: focal length as a multiple of the frame's long
# side. COLMAP's own default is 1.2 (a narrow lens). A phone's main camera is
# nearer 0.75 to 0.8, and starting from 1.2 made the solve fail or fragment in
# three runs out of three on the synthetic room, against none at 0.8.
FOCAL_FACTOR = 0.8


class ReconstructionFailed(Exception):
    """COLMAP could not build a usable model from the frames."""


def make_pairs(
    n: int,
    loop: bool,
    window: int = 8,
    far: tuple[int, ...] = (16, 32),
    loop_span: int = LOOP_SPAN,
) -> list[tuple[int, int]]:
    """Frame index pairs to match. Always near-in-time pairs; with loop=True,
    also every pair between the first and last loop_span frames."""
    pairs: set[tuple[int, int]] = set()
    for i in range(n):
        for k in (*range(1, window + 1), *far):
            if i + k < n:
                pairs.add((i, i + k))
    if loop:
        for i in range(min(loop_span, n)):
            for j in range(max(n - loop_span, 0), n):
                if i < j:
                    pairs.add((i, j))
    return sorted(pairs)


@dataclass
class Solve:
    """A camera solve as plain data, in whatever world frame it is currently in."""

    all_names: list[str]  # every frame given to the solver, in time order
    names: list[str]  # the frames it managed to place, in time order
    cam_from_world: dict[str, np.ndarray]  # 3x4 [R | t]: world point -> camera coordinates
    centres: dict[str, np.ndarray]  # camera position in the world
    width: int
    height: int
    camera_model: str
    camera_params: list[float]
    points: np.ndarray  # (M, 3)
    colors: np.ndarray  # (M, 3) uint8, RGB
    reproj_error: float  # mean, in pixels
    n_models: int  # how many disconnected models COLMAP produced
    model_dir: Path | None  # COLMAP's own files for this model (its original frame and units)
    # How many 3D points were tracked in both the start and the end of the video.
    # Zero means the loop never closed. None means not known (an open solve).
    loop_links: int | None = None

    def _camera(self):
        import pycolmap

        return pycolmap.Camera(
            model=self.camera_model, width=self.width, height=self.height, params=list(self.camera_params)
        )

    def normalize(self, pts_px: np.ndarray) -> np.ndarray:
        """Pixel positions (N, 2) -> undistorted normalised camera coordinates (N, 2)."""
        pts = np.asarray(pts_px, dtype=float).reshape(-1, 2)
        return np.asarray(self._camera().cam_from_img(pts), dtype=float).reshape(-1, 2)

    def project(self, world: np.ndarray, name: str) -> tuple[np.ndarray, np.ndarray]:
        """World points (N, 3) -> pixel positions (N, 2) and depths (N,).

        Points at or behind the camera get NaN pixel positions.
        """
        world = np.asarray(world, dtype=float).reshape(-1, 3)
        T = self.cam_from_world[name]
        cam = world @ T[:, :3].T + T[:, 3]
        depth = cam[:, 2].copy()
        px = np.full((len(world), 2), np.nan)
        ahead = depth > 1e-9
        if ahead.any():
            px[ahead] = np.asarray(self._camera().img_from_cam(cam[ahead]), dtype=float).reshape(-1, 2)
        return px, depth

    def sees(self, world: np.ndarray, name: str) -> np.ndarray:
        """Which world points (N, 3) fall inside frame `name`'s picture.

        Being in front of the camera with a pixel position inside the image is
        not enough: a strongly distorting lens model can fold a point from far
        outside the view back into the image. Mapping the pixel back must give
        the direction the point really lies in.
        """
        world = np.asarray(world, dtype=float).reshape(-1, 3)
        px, depth = self.project(world, name)
        with np.errstate(invalid="ignore"):
            inside = (
                (depth > 0)
                & (px[:, 0] >= 0) & (px[:, 0] <= self.width)
                & (px[:, 1] >= 0) & (px[:, 1] <= self.height)
            )
        if inside.any():
            T = self.cam_from_world[name]
            cam = world[inside] @ T[:, :3].T + T[:, 3]
            true_dir = cam[:, :2] / cam[:, 2:3]
            back = self.normalize(px[inside])
            inside[np.flatnonzero(inside)] = np.linalg.norm(back - true_dir, axis=1) < 1e-3 * (
                1.0 + np.linalg.norm(true_dir, axis=1)
            )
        return inside

    def transformed(self, s: float, R: np.ndarray, t: np.ndarray) -> "Solve":
        """The same solve expressed in a new world frame, X' = s R X + t."""
        R = np.asarray(R, dtype=float)
        t = np.asarray(t, dtype=float)
        cam_from_world = {}
        for name, T in self.cam_from_world.items():
            R_new = T[:, :3] @ R.T
            cam_from_world[name] = np.hstack([R_new, (s * T[:, 3] - R_new @ t)[:, None]])
        return replace(
            self,
            cam_from_world=cam_from_world,
            centres={n: s * R @ c + t for n, c in self.centres.items()},
            points=s * self.points @ R.T + t,
        )

    def up_direction(self) -> np.ndarray:
        """Unit vector pointing up in the world, taken from how the cameras were held.

        A camera's image y axis points down, so its negative is that camera's
        idea of up. Averaged over the walk this is close to true vertical.
        """
        ups = np.array([-self.cam_from_world[n][1, :3] for n in self.names])
        mean = ups.mean(axis=0)
        norm = np.linalg.norm(mean)
        return mean / norm if norm > 1e-9 else np.array([0.0, 0.0, 1.0])


def solve(
    frame_set: FrameSet,
    work_dir: Path,
    loop: bool,
    focal_factor: float = FOCAL_FACTOR,
    pairs: list[tuple[int, int]] | None = None,
) -> Solve:
    """Run COLMAP on the frames. loop=True is the closed solve, False the open one.

    `pairs` replaces the usual walk-order matching, for frames that did not
    come from a walk (a folder of photos). Loop links are then not counted.
    """
    import pycolmap

    pycolmap.logging.minloglevel = 2  # errors only; COLMAP is very chatty
    pycolmap.set_random_seed(0)  # repeatable runs (to within a few points; matching is multi-threaded)

    work_dir = Path(work_dir)
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)
    database = work_dir / "database.db"
    names = list(frame_set.names)

    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = "SIMPLE_RADIAL"
    reader.default_focal_length_factor = focal_factor
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.use_gpu = False
    extraction.sift.max_num_features = 2000 if max(frame_set.size) < 800 else 4000

    pair_list = pairs if pairs is not None else make_pairs(len(names), loop)
    pairs_file = work_dir / "pairs.txt"
    pairs_file.write_text("\n".join(f"{names[i]} {names[j]}" for i, j in pair_list), encoding="utf-8")
    pairing = pycolmap.ImportedPairingOptions()
    pairing.match_list_path = str(pairs_file)
    matching = pycolmap.FeatureMatchingOptions()
    matching.use_gpu = False

    mapper = pycolmap.IncrementalPipelineOptions()
    mapper.ba_global_frames_ratio = 1.4
    mapper.ba_global_points_ratio = 1.4
    mapper.ba_local_max_num_iterations = 15
    mapper.ba_global_max_num_iterations = 20
    mapper.ba_global_max_refinements = 2

    try:
        pycolmap.extract_features(
            database,
            frame_set.dir,
            image_names=names,
            camera_mode=pycolmap.CameraMode.SINGLE,
            reader_options=reader,
            extraction_options=extraction,
        )
        pycolmap.match_image_pairs(database, pairing_options=pairing, matching_options=matching)
        models = pycolmap.incremental_mapping(database, frame_set.dir, work_dir / "sparse", options=mapper)
    except Exception as exc:  # COLMAP raises plain exceptions for many failure kinds
        raise ReconstructionFailed(f"COLMAP stopped with an error: {exc}") from exc

    if not models:
        raise ReconstructionFailed("COLMAP found no camera positions; the footage has too little trackable detail")
    index, rec = max(models.items(), key=lambda kv: kv[1].num_reg_images())
    if rec.num_reg_images() < MIN_REGISTERED:
        raise ReconstructionFailed(
            f"COLMAP placed only {rec.num_reg_images()} of {len(names)} frames; that is too few to be a scan"
        )

    cam_from_world, centres, camera = {}, {}, None
    id_to_name = {}
    for image_id, image in rec.images.items():
        if not image.has_pose:
            continue
        id_to_name[image_id] = image.name
        cam_from_world[image.name] = np.asarray(image.cam_from_world().matrix(), dtype=float)
        centres[image.name] = np.asarray(image.projection_center(), dtype=float)
        camera = rec.cameras[image.camera_id]

    points = np.array([p.xyz for p in rec.points3D.values()], dtype=float).reshape(-1, 3)
    colors = np.array([p.color for p in rec.points3D.values()], dtype=np.uint8).reshape(-1, 3)

    loop_links = None
    if loop and pairs is None:
        span = max(1, min(LOOP_SPAN, len(names) // 3))
        head, tail = set(names[:span]), set(names[-span:])
        loop_links = 0
        for point in rec.points3D.values():
            seen_in = {id_to_name.get(e.image_id) for e in point.track.elements}
            if seen_in & head and seen_in & tail:
                loop_links += 1

    return Solve(
        loop_links=loop_links,
        all_names=names,
        names=[n for n in names if n in cam_from_world],
        cam_from_world=cam_from_world,
        centres=centres,
        width=int(camera.width),
        height=int(camera.height),
        camera_model=camera.model.name,
        camera_params=[float(v) for v in camera.params],
        points=points,
        colors=colors,
        reproj_error=float(rec.compute_mean_reprojection_error()),
        n_models=len(models),
        model_dir=work_dir / "sparse" / str(index),
    )
