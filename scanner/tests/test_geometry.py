import numpy as np

from roomscan import geometry


def test_fit_similarity_recovers_known_transform():
    rng = np.random.default_rng(1)
    src = rng.normal(size=(20, 3))
    R = geometry.rotation_to_z_up(np.array([1.0, 2.0, 3.0]) / np.sqrt(14))
    dst = 2.5 * src @ R.T + np.array([1.0, -2.0, 3.0])
    s, R2, t = geometry.fit_similarity(src, dst)
    assert abs(s - 2.5) < 1e-9
    assert np.allclose(geometry.apply_similarity(src, s, R2, t), dst)


def test_apply_similarity_accepts_a_single_point():
    out = geometry.apply_similarity(np.array([1.0, 0.0, 0.0]), 2.0, np.eye(3), np.array([0.0, 1.0, 0.0]))
    assert out.shape == (3,) and np.allclose(out, [2.0, 1.0, 0.0])


def test_rotation_to_z_up_handles_already_up_and_straight_down():
    for up in ([0, 0, 1.0], [0, 0, -1.0]):
        R = geometry.rotation_to_z_up(np.array(up))
        assert np.allclose(R @ np.array(up), [0, 0, 1])
        assert np.isclose(np.linalg.det(R), 1.0)


def test_rotation_to_z_up_general_direction():
    up = np.array([0.3, -0.5, 0.2])
    up /= np.linalg.norm(up)
    R = geometry.rotation_to_z_up(up)
    assert np.allclose(R @ up, [0, 0, 1])
    assert np.allclose(R @ R.T, np.eye(3))
    assert np.isclose(np.linalg.det(R), 1.0)
