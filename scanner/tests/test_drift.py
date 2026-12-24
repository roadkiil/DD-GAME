import numpy as np
import pytest

from roomscan import drift, geometry, sfm


def path_solve(centres):
    """A Solve holding only a camera path; drift needs nothing else."""
    names = [f"{i:06d}.jpg" for i in range(len(centres))]
    return sfm.Solve(
        all_names=names, names=list(names),
        cam_from_world={n: np.hstack([np.eye(3), -c[:, None]]) for n, c in zip(names, centres)},
        centres={n: np.array(c, dtype=float) for n, c in zip(names, centres)},
        width=640, height=480, camera_model="SIMPLE_PINHOLE", camera_params=[500.0, 320.0, 240.0],
        points=np.zeros((0, 3)), colors=np.zeros((0, 3), np.uint8), reproj_error=0.0, n_models=1, model_dir=None,
    )


def circle(n=30, radius=50.0, sweep=1.5 * np.pi):
    a = np.linspace(0, sweep, n)
    return np.stack([radius * np.cos(a), radius * np.sin(a), 0.1 * np.arange(n)], axis=1)


def test_identical_solves_have_zero_drift():
    c = circle()
    s = path_solve(c)
    r = drift.measure_drift(s, s)
    assert r.drift < 1e-9 and r.drift_pct_of_path < 1e-9
    assert abs(r.path_length - np.linalg.norm(np.diff(c, axis=0), axis=1).sum()) < 1e-6
    assert abs(r.end_start_offset - np.linalg.norm(c[0] - c[-1])) < 1e-9


def test_known_bend_in_open_solve_is_measured():
    c = circle()
    bent = c.copy()
    ramp = np.clip((np.arange(30) - 10) / 19.0, 0, 1)  # zero over the first third, one at the end
    bent[:, 2] += 4.0 * ramp
    r = drift.measure_drift(path_solve(c), path_solve(bent))
    assert abs(r.drift - 4.0) < 0.05
    assert abs(r.drift_pct_of_path - 4.0 / r.path_length * 100) < 0.05


def test_open_solve_in_another_frame_and_scale_gives_same_drift():
    c = circle()
    bent = c.copy()
    bent[:, 2] += 4.0 * np.clip((np.arange(30) - 10) / 19.0, 0, 1)
    R = geometry.rotation_to_z_up(np.array([0.6, 0.0, 0.8]))
    moved = path_solve(bent).transformed(0.37, R, np.array([5.0, -3.0, 9.0]))
    a = drift.measure_drift(path_solve(c), path_solve(bent))
    b = drift.measure_drift(path_solve(c), moved)
    assert abs(a.drift - b.drift) < 1e-6


def test_missing_open_solve_reports_none_with_note():
    r = drift.measure_drift(path_solve(circle()), None)
    assert r.drift is None and r.drift_pct_of_path is None and "open solve" in r.note
    assert r.end_start_offset > 0 and r.path_length > 0


def test_too_few_common_frames_reports_none_with_note():
    closed = path_solve(circle())
    open_ = path_solve(circle())
    open_.names = open_.names[:6]
    r = drift.measure_drift(closed, open_)
    assert r.drift is None and "6" in r.note


def test_only_frames_placed_in_both_solves_are_compared():
    c = circle()
    closed, open_ = path_solve(c), path_solve(c)
    open_.names = open_.names[:-3]  # the open solve lost the last three frames
    r = drift.measure_drift(closed, open_)
    assert r.drift < 1e-9 and "27" in r.note


@pytest.mark.slow
def test_closed_loop_scene_offset_near_zero_and_drift_small(scene_full, scene_full_cm):
    s, _, _ = geometry.fit_similarity(
        np.array([scene_full.closed.centres[n] for n in scene_full.closed.names]),
        np.array([scene_full_cm.centres[n] for n in scene_full.closed.names]),
    )
    r = drift.measure_drift(scene_full.closed, scene_full.open)
    assert r.end_start_offset * s < 1.0
    assert 0 <= r.drift * s < 5.0


@pytest.mark.slow
def test_open_path_scene_offset_matches_true_gap(scene_partial, scene_partial_cm):
    r = drift.measure_drift(scene_partial_cm, scene_partial.open)
    assert abs(r.end_start_offset - scene_partial.truth["end_start_gap_cm"]) < 2.0


@pytest.mark.slow
def test_drift_is_not_measured_when_the_loop_never_closed(scene_partial, scene_partial_cm):
    # the walk did not return to its start, so the "closed" solve is no different from the open
    # one and comparing them would always give a reassuring zero
    assert scene_partial.closed.loop_links == 0
    r = drift.measure_drift(scene_partial_cm, scene_partial.open)
    assert r.drift is None and r.drift_pct_of_path is None
    assert "did not close" in r.note


@pytest.mark.slow
def test_closed_loop_scene_has_loop_links(scene_full):
    assert scene_full.closed.loop_links >= drift.MIN_LOOP_LINKS


def test_few_loop_links_means_drift_is_not_measured():
    closed = path_solve(circle())
    closed.loop_links = 3
    r = drift.measure_drift(closed, path_solve(circle()))
    assert r.drift is None and "did not close" in r.note


def test_straight_start_does_not_invent_drift():
    # a rectangular walk: the first third is a straight line, which leaves the
    # roll of a centres-only alignment undetermined
    leg = np.linspace(0, 300, 16)
    c = np.concatenate([
        np.stack([leg, 0 * leg, 0 * leg], 1), np.stack([300 + 0 * leg, leg, 0 * leg], 1)[1:],
        np.stack([300 - leg, 300 + 0 * leg, 0 * leg], 1)[1:], np.stack([0 * leg, 300 - leg, 0 * leg], 1)[1:-1],
    ])
    for seed in range(5):
        noisy = c + np.random.default_rng(seed).normal(scale=0.2, size=c.shape)
        r = drift.measure_drift(path_solve(c), path_solve(noisy))
        assert r.drift < 3.0, f"seed {seed}: {r.drift:.1f}"


def test_offset_says_when_the_videos_own_ends_were_not_placed():
    s = path_solve(circle())
    assert drift.measure_drift(s, s).ends_placed is True
    s.names = s.names[2:-1]
    assert drift.measure_drift(s, None).ends_placed is False
