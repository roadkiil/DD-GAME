import numpy as np

from roomscan import ply


def test_ply_round_trip(tmp_path):
    xyz = np.array([[0, 0, 0], [100.5, -20, 3]], dtype=np.float32)
    rgb = np.array([[255, 0, 0], [1, 2, 3]], dtype=np.uint8)
    ply.write_ply(tmp_path / "a.ply", xyz, rgb)
    head = (tmp_path / "a.ply").read_bytes()[:200]
    assert head.startswith(b"ply\nformat binary_little_endian 1.0\n")
    assert b"element vertex 2" in head and b"property uchar red" in head
    xyz2, rgb2 = ply.read_ply(tmp_path / "a.ply")
    assert np.array_equal(xyz2, xyz) and np.array_equal(rgb2, rgb)


def test_ply_accepts_float64_and_empty(tmp_path):
    ply.write_ply(tmp_path / "b.ply", np.zeros((0, 3)), np.zeros((0, 3), dtype=np.uint8))
    xyz, rgb = ply.read_ply(tmp_path / "b.ply")
    assert xyz.shape == (0, 3) and rgb.shape == (0, 3)
