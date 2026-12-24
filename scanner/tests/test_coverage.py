import numpy as np
import pytest

from roomscan import coverage, sfm

F, W, H = 300.0, 640, 480


def ring_solve(yaws_deg, points, pitch_deg=0.0):
    """Cameras at the origin region looking outward at the given yaws (0 = +x, Z up)."""
    names, cam_from_world, centres = [], {}, {}
    for i, yaw in enumerate(yaws_deg):
        a, p = np.radians(yaw), np.radians(pitch_deg)
        forward = np.array([np.cos(a) * np.cos(p), np.sin(a) * np.cos(p), np.sin(p)])
        right = np.cross(forward, [0.0, 0.0, 1.0])
        right /= np.linalg.norm(right)
        down = np.cross(forward, right)
        R = np.stack([right, down, forward])  # rows: camera axes in the world
        c = 0.5 * np.array([np.cos(a), np.sin(a), 0.0])
        name = f"{i:06d}.jpg"
        names.append(name)
        cam_from_world[name] = np.hstack([R, (-R @ c)[:, None]])
        centres[name] = c
    return sfm.Solve(
        all_names=names, names=names, cam_from_world=cam_from_world, centres=centres,
        width=W, height=H, camera_model="SIMPLE_PINHOLE", camera_params=[F, W / 2, H / 2],
        points=np.asarray(points, dtype=float), colors=np.zeros((len(points), 3), np.uint8),
        reproj_error=0.0, n_models=1, model_dir=None,
    )


def sphere_points(n=20000, radius=200.0, seed=0):
    v = np.random.default_rng(seed).normal(size=(n, 3))
    return radius * v / np.linalg.norm(v, axis=1, keepdims=True)


def test_labels_are_plain_language():
    assert coverage.describe(0, 0) == "straight ahead of the starting view, at eye level"
    assert coverage.describe(180, 75) == "behind the starting view, ceiling"
    assert coverage.describe(90, -75) == "to the right of the starting view, floor"
    assert coverage.describe(270, 30) == "to the left of the starting view, high up"
    assert coverage.describe(350, -30) == "straight ahead of the starting view, low down"


def test_bins_cover_the_sphere_once():
    pts = sphere_points()
    r = coverage.measure_coverage(ring_solve(range(0, 360, 10), pts))
    assert r.n_bins == 24 * 12 == len(r.bins)
    assert sum(b.points for b in r.bins) == len(pts)
    assert len({b.index for b in r.bins}) == r.n_bins


def test_azimuth_runs_clockwise_from_the_first_view():
    s = ring_solve([0, 10, 20], sphere_points())
    assert coverage.bin_for_direction(s, np.array([200.0, 0.0, 0.0]))[0] == 0  # ahead
    right = coverage.bin_for_direction(s, np.array([0.0, -200.0, 0.0]))  # +x forward, Z up: right is -y
    assert right[0] == 6  # 90 degrees in 15 degree bins
    up = coverage.bin_for_direction(s, np.array([0.0, 0.0, 200.0]))
    assert up[1] == 11


def test_direction_with_no_camera_looking_is_not_filmed():
    pts = sphere_points()
    pts = pts[pts[:, 0] > 0]  # points only exist where the cameras looked
    r = coverage.measure_coverage(ring_solve([-30, -15, 0, 15, 30], pts))
    behind = coverage.bin_for_direction(ring_solve([-30, -15, 0, 15, 30], pts), np.array([-200.0, 0.0, 0.0]))
    unfilmed = {b.index for b in r.not_filmed}
    few = {b.index for b in r.few_points}
    assert behind in unfilmed and behind not in few
    assert 0.4 < r.filmed_fraction < 0.6  # points fill the front hemisphere, plus edge patches


def test_filmed_patch_without_points_is_few_points():
    pts = sphere_points()
    d = pts / np.linalg.norm(pts, axis=1, keepdims=True)
    hole = (d[:, 1] > 0.94)  # a featureless patch around +y, about 20 degrees across
    s = ring_solve(range(0, 360, 10), pts[~hole])
    r = coverage.measure_coverage(s)
    b = coverage.bin_for_direction(s, np.array([0.0, 200.0, 0.0]))
    assert b in {x.index for x in r.few_points} and b not in {x.index for x in r.not_filmed}
    ahead = coverage.bin_for_direction(s, np.array([200.0, 0.0, 0.0]))
    assert ahead not in {x.index for x in r.few_points} | {x.index for x in r.not_filmed}


def test_every_bin_is_in_at_most_one_list():
    r = coverage.measure_coverage(ring_solve(range(0, 180, 10), sphere_points(4000)))
    assert not {b.index for b in r.few_points} & {b.index for b in r.not_filmed}


def test_summary_groups_patches_by_label():
    pts = sphere_points()
    pts = pts[np.abs(pts[:, 2]) < 200.0 * np.sin(np.radians(35))]  # nothing above or below the cameras' view
    r = coverage.measure_coverage(ring_solve(range(0, 360, 10), pts))
    lines = coverage.summarise(r.not_filmed)
    assert len(lines) == len(set(lines)) and len(lines) <= 20
    assert any(line.startswith("ceiling, in every direction (") and "patches" in line for line in lines)
    assert coverage.summarise([]) == []


def test_no_points_at_all_does_not_crash():
    r = coverage.measure_coverage(ring_solve([0, 10, 20], np.zeros((0, 3))))
    assert r.n_bins == 288 and r.few_points == [] and len(r.not_filmed) == 288


@pytest.mark.slow
def test_blank_wall_is_few_points_not_unfilmed(scene_full, scene_full_cm):
    r = coverage.measure_coverage(scene_full_cm)
    b = coverage.bin_for_direction(scene_full_cm, np.array(scene_full.truth["blank_wall_centre_cm"], dtype=float))
    few, unfilmed = {x.index for x in r.few_points}, {x.index for x in r.not_filmed}
    assert b in few and b not in unfilmed


@pytest.mark.slow
def test_unfilmed_wall_is_not_filmed(scene_partial, scene_partial_cm):
    r = coverage.measure_coverage(scene_partial_cm)
    b = coverage.bin_for_direction(scene_partial_cm, np.array(scene_partial.truth["unfilmed_wall_centre_cm"], dtype=float))
    few, unfilmed = {x.index for x in r.few_points}, {x.index for x in r.not_filmed}
    assert b in unfilmed and b not in few


@pytest.mark.slow
def test_textured_marker_wall_is_in_neither_list(scene_full, scene_full_cm):
    r = coverage.measure_coverage(scene_full_cm)
    listed = {x.index for x in r.few_points} | {x.index for x in r.not_filmed}
    for centre in scene_full.truth["marker_centres_cm"].values():
        assert coverage.bin_for_direction(scene_full_cm, np.array(centre)) not in listed


def _bin(az, el):
    return coverage.Bin(index=(0, 0), azimuth_deg=az, elevation_deg=el, label=coverage.describe(az, el),
                        points=0, frames_seeing=0, centre=[0.0, 0.0, 0.0])


def test_summary_collapses_a_height_missing_on_all_four_sides():
    bins = [_bin(az, 75) for az in (0, 90, 180, 270, 285)] + [_bin(90, 0)]
    assert coverage.summarise(bins) == [
        "ceiling, in every direction (5 patches)",
        "to the right of the starting view, at eye level (1 patch)",
    ]


def test_summary_does_not_collapse_three_sides():
    lines = coverage.summarise([_bin(az, 75) for az in (0, 90, 180)])
    assert len(lines) == 3 and not any("every direction" in line for line in lines)


def test_lens_distortion_does_not_turn_unfilmed_into_filmed():
    # with a strongly barrel-distorted lens, projecting a far off-axis point can fold
    # it back inside the image; such a point was never really seen
    pts = sphere_points()
    pts = pts[np.abs(pts[:, 2]) < 200.0 * np.sin(np.radians(35))]
    plain = ring_solve(range(0, 360, 10), pts)
    bent = ring_solve(range(0, 360, 10), pts)
    bent.camera_model, bent.camera_params = "SIMPLE_RADIAL", [F, W / 2, H / 2, -0.10]
    up = coverage.bin_for_direction(plain, np.array([0.0, 20.0, 200.0]))
    for s in (plain, bent):
        r = coverage.measure_coverage(s)
        assert up in {b.index for b in r.not_filmed}
        assert up not in {b.index for b in r.few_points}
    assert len(coverage.measure_coverage(bent).not_filmed) == len(coverage.measure_coverage(plain).not_filmed)
