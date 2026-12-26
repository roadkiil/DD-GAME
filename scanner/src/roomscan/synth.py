"""Synthetic room renderer: a test tool, not part of the scan itself.

Renders a walkthrough video of a box-shaped room whose dimensions, marker
positions and camera path are all known, so the scan pipeline's numbers can
be checked against the truth instead of trusted.

The room is 400 x 300 x 250 cm with x in [0, 400], y in [0, 300], z up.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

ROOM_CM = (400.0, 300.0, 250.0)
MARKER_EDGE_CM = 18.0
MARKER_BORDER_CM = 3.0
PX_PER_CM = 3.0
BLANK_BAND_CM = 80.0
CAMERA_HEIGHT_CM = 150.0
VIDEO_FPS = 10.0

# marker id -> (wall, u, v): centre position on that wall, measured from the
# wall's top-left corner as seen from inside the room.
MARKER_LAYOUT = {0: ("y1", 120.0, 115.0), 1: ("x1", 150.0, 125.0), 2: ("y0", 140.0, 120.0)}


@dataclass
class SceneSpec:
    sweep_deg: float = 360.0
    n_frames: int = 60
    width: int = 640
    height: int = 480
    focal: float = 470.0
    with_markers: bool = True
    seed: int = 0


def _planes() -> dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, float, float]]:
    """Each surface as (origin, U, V, size_u, size_v).

    For the four walls the origin is the top-left corner seen from inside,
    U points to the viewer's right and V points down, so a texture drawn
    the normal way up appears un-mirrored to a camera in the room.
    """
    W, D, H = ROOM_CM
    down = np.array([0.0, 0.0, -1.0])
    return {
        "x0": (np.array([0.0, 0.0, H]), np.array([0.0, 1.0, 0.0]), down, D, H),
        "x1": (np.array([W, D, H]), np.array([0.0, -1.0, 0.0]), down, D, H),
        "y0": (np.array([W, 0.0, H]), np.array([-1.0, 0.0, 0.0]), down, W, H),
        "y1": (np.array([0.0, D, H]), np.array([1.0, 0.0, 0.0]), down, W, H),
        "z0": (np.array([0.0, 0.0, 0.0]), np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]), W, D),
        "z1": (np.array([0.0, 0.0, H]), np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]), W, D),
    }


def _texture(rng: np.random.Generator, size_u: float, size_v: float) -> np.ndarray:
    """Feature-rich random texture: layered noise plus random shapes."""
    h, w = int(size_v * PX_PER_CM), int(size_u * PX_PER_CM)
    img = np.zeros((h, w, 3), np.float32)
    for cell in (4, 16, 64, 256):
        small = rng.random((h // cell + 2, w // cell + 2, 3)).astype(np.float32)
        img += cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    img = (img / 4 * 255).clip(0, 255).astype(np.uint8)
    for _ in range(int(size_u * size_v / 800)):
        colour = tuple(int(v) for v in rng.integers(0, 255, 3))
        x, y = int(rng.integers(0, w)), int(rng.integers(0, h))
        r = int(rng.integers(8, 60))
        if rng.random() < 0.5:
            cv2.circle(img, (x, y), r, colour, -1)
        else:
            cv2.rectangle(img, (x, y), (x + r, y + int(r * rng.uniform(0.4, 2))), colour, -1)
    return img


def _marker_centre(marker_id: int) -> np.ndarray:
    wall, u, v = MARKER_LAYOUT[marker_id]
    origin, U, V, _, _ = _planes()[wall]
    return origin + u * U + v * V


def _build_textures(spec: SceneSpec) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(spec.seed)
    planes = _planes()
    textures = {name: _texture(rng, p[3], p[4]) for name, p in planes.items()}

    # the blank band: a plain painted strip in the middle of the x = 0 wall
    band0 = int((planes["x0"][3] - BLANK_BAND_CM) / 2 * PX_PER_CM)
    band1 = band0 + int(BLANK_BAND_CM * PX_PER_CM)
    textures["x0"][:, band0:band1] = 205

    if spec.with_markers:
        dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
        side = int(round(MARKER_EDGE_CM * PX_PER_CM))
        pad = int(round(MARKER_BORDER_CM * PX_PER_CM))
        for marker_id, (wall, u, v) in MARKER_LAYOUT.items():
            marker = cv2.aruco.generateImageMarker(dictionary, marker_id, side)
            marker = cv2.copyMakeBorder(marker, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255)
            x0 = int(round(u * PX_PER_CM - marker.shape[1] / 2))
            y0 = int(round(v * PX_PER_CM - marker.shape[0] / 2))
            textures[wall][y0 : y0 + marker.shape[0], x0 : x0 + marker.shape[1]] = cv2.cvtColor(
                marker, cv2.COLOR_GRAY2BGR
            )
    return textures


def _camera_path(spec: SceneSpec) -> tuple[np.ndarray, np.ndarray]:
    """Camera centres and look-at targets, one row per frame."""
    W, D, _ = ROOM_CM
    centre = np.array([W / 2, D / 2, CAMERA_HEIGHT_CM])
    if spec.sweep_deg >= 360.0:
        angles = np.linspace(0.0, 2 * np.pi, spec.n_frames)  # last pose equals the first
    else:
        half = np.radians(spec.sweep_deg) / 2
        angles = np.linspace(-half, half, spec.n_frames)  # centred on +x: x = 0 wall never seen
    c, s = np.cos(angles), np.sin(angles)
    centres = centre + np.stack([70 * c, 50 * s, 15 * np.sin(3 * angles)], axis=1)
    targets = centre + np.stack([300 * c, 300 * s, -20 + 30 * np.sin(2 * angles)], axis=1)
    return centres, targets


def _look_at(centre: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Camera-to-world rotation with x right, y down, z forward."""
    z = target - centre
    z = z / np.linalg.norm(z)
    x = np.cross(z, [0.0, 0.0, 1.0])
    x = x / np.linalg.norm(x)
    y = np.cross(z, x)
    return np.stack([x, y, z], axis=1)


def _render(spec, planes, textures, rays_cam, centre, R_world_from_cam) -> np.ndarray:
    rays = rays_cam @ R_world_from_cam.T
    out = np.zeros((spec.height, spec.width, 3), np.uint8)
    nearest = np.full((spec.height, spec.width), np.inf)
    for name, (origin, U, V, size_u, size_v) in planes.items():
        normal = np.cross(U, V)
        denom = rays @ normal
        denom = np.where(np.abs(denom) < 1e-12, 1e-12, denom)
        dist = ((origin - centre) @ normal) / denom
        hit = centre + rays * dist[..., None]
        u = (hit - origin) @ U
        v = (hit - origin) @ V
        ok = (dist > 1e-6) & (u >= 0) & (u <= size_u) & (v >= 0) & (v <= size_v) & (dist < nearest)
        sample = cv2.remap(
            textures[name],
            (u * PX_PER_CM).astype(np.float32),
            (v * PX_PER_CM).astype(np.float32),
            cv2.INTER_LINEAR,
        )
        out[ok] = sample[ok]
        nearest[ok] = dist[ok]
    return cv2.GaussianBlur(out, (0, 0), 0.7)


def render_scene(spec: SceneSpec, out_dir: Path) -> dict:
    """Render the scene to out_dir/video.mp4 and out_dir/truth.json."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    planes = _planes()
    textures = _build_textures(spec)
    centres, targets = _camera_path(spec)

    px, py = np.meshgrid(np.arange(spec.width) + 0.5, np.arange(spec.height) + 0.5)
    rays_cam = np.stack(
        [(px - spec.width / 2) / spec.focal, (py - spec.height / 2) / spec.focal, np.ones_like(px)],
        axis=-1,
    )

    writer = cv2.VideoWriter(
        str(out_dir / "video.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), VIDEO_FPS, (spec.width, spec.height)
    )
    if not writer.isOpened():
        raise RuntimeError("could not open a video writer for the synthetic scene")
    for centre, target in zip(centres, targets):
        writer.write(_render(spec, planes, textures, rays_cam, centre, _look_at(centre, target)))
    writer.release()

    marker_centres = {i: _marker_centre(i) for i in MARKER_LAYOUT}
    W, D, H = ROOM_CM
    wall_centre = [0, int(D / 2), int(H / 2)]
    truth = {
        "room_cm": [int(W), int(D), int(H)],
        "marker_edge_cm": MARKER_EDGE_CM,
        "marker_centres_cm": {str(i): [float(v) for v in c] for i, c in marker_centres.items()},
        "marker_dists_cm": {
            f"{a}-{b}": float(np.linalg.norm(marker_centres[a] - marker_centres[b]))
            for a, b in ((0, 1), (0, 2), (1, 2))
        },
        "camera_centres_cm": [[float(v) for v in c] for c in centres],
        "end_start_gap_cm": float(np.linalg.norm(centres[0] - centres[-1])),
        "blank_wall_centre_cm": wall_centre,
        "unfilmed_wall_centre_cm": None if spec.sweep_deg >= 360.0 else wall_centre,
    }
    (out_dir / "truth.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
    return truth
