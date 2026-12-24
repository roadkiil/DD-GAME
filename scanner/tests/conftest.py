"""Shared fixtures: synthetic scenes rendered once, solved once, reused by every slow test.

Rendering and solving a scene takes a couple of minutes, so results are
cached on disk under .test-cache/, keyed by the source of the modules that
produce them. Delete that folder to force a clean run.
"""

import hashlib
import pickle
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

CACHE = Path(__file__).resolve().parent.parent / ".test-cache"


def _key(name: str) -> str:
    import cv2
    import pycolmap

    from roomscan import frames, geometry, sfm, synth

    h = hashlib.sha256(name.encode())
    for mod in (synth, frames, sfm, geometry):
        h.update(Path(mod.__file__).read_bytes())
    h.update(Path(__file__).read_bytes())
    h.update(f"{pycolmap.__version__}|{cv2.__version__}|{np.__version__}".encode())
    return h.hexdigest()[:16]


def _scene(name: str, spec) -> SimpleNamespace:
    from roomscan import frames, sfm, synth

    root = CACHE / f"{name}-{_key(name)}"
    pickled = root / "scene.pkl"
    if pickled.exists():
        return pickle.loads(pickled.read_bytes())
    root.mkdir(parents=True, exist_ok=True)
    truth = synth.render_scene(spec, root)
    # blur_ratio=0: keep every frame, including the soft ones facing the blank wall
    frame_set = frames.extract_frames(root / "video.mp4", root / "frames", fps=10, blur_ratio=0.0)
    scene = SimpleNamespace(
        dir=root,
        video=root / "video.mp4",
        truth=truth,
        frames=frame_set,
        closed=sfm.solve(frame_set, root / "closed", loop=True),
        open=sfm.solve(frame_set, root / "open", loop=False),
    )
    pickled.write_bytes(pickle.dumps(scene))
    return scene


@pytest.fixture(scope="session")
def scene_full():
    from roomscan import synth

    return _scene("full", synth.SceneSpec())


@pytest.fixture(scope="session")
def scene_partial():
    from roomscan import synth

    return _scene("partial", synth.SceneSpec(sweep_deg=250))


def _in_truth_frame(scene):
    """The closed solve mapped onto the truth frame (centimetres, room axes)."""
    from roomscan import geometry

    solve = scene.closed
    truth_centres = np.array(scene.truth["camera_centres_cm"])
    idx = [solve.all_names.index(n) for n in solve.names]
    s, R, t = geometry.fit_similarity(np.array([solve.centres[n] for n in solve.names]), truth_centres[idx])
    return solve.transformed(s, R, t)


@pytest.fixture(scope="session")
def scene_full_cm(scene_full):
    return _in_truth_frame(scene_full)


@pytest.fixture(scope="session")
def scene_partial_cm(scene_partial):
    return _in_truth_frame(scene_partial)
