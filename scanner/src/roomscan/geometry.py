"""Similarity transforms: scale, rotation and translation between 3D frames."""

from __future__ import annotations

import numpy as np


def fit_similarity(src: np.ndarray, dst: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """Least-squares (s, R, t) with dst ~ s * R @ src + t (Umeyama's method)."""
    src = np.asarray(src, dtype=float)
    dst = np.asarray(dst, dtype=float)
    if src.shape != dst.shape or src.ndim != 2 or src.shape[1] != 3 or len(src) < 3:
        raise ValueError("fit_similarity needs two (N, 3) arrays with N >= 3")
    mu_s, mu_d = src.mean(axis=0), dst.mean(axis=0)
    a, b = src - mu_s, dst - mu_d
    U, S, Vt = np.linalg.svd(b.T @ a / len(src))
    D = np.diag([1.0, 1.0, np.sign(np.linalg.det(U @ Vt)) or 1.0])
    R = U @ D @ Vt
    var = (a**2).sum() / len(src)
    if var <= 0:
        raise ValueError("fit_similarity: source points are all the same")
    s = float(np.trace(np.diag(S) @ D) / var)
    t = mu_d - s * R @ mu_s
    return s, R, t


def apply_similarity(pts: np.ndarray, s: float, R: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Map points (N, 3) or a single point (3,) through X' = s R X + t."""
    pts = np.asarray(pts, dtype=float)
    return s * pts @ np.asarray(R).T + np.asarray(t)


def rotation_to_z_up(up: np.ndarray) -> np.ndarray:
    """Rotation matrix that takes the unit vector `up` onto (0, 0, 1)."""
    u = np.asarray(up, dtype=float)
    u = u / np.linalg.norm(u)
    z = np.array([0.0, 0.0, 1.0])
    c = float(u @ z)
    if c > 1 - 1e-12:
        return np.eye(3)
    if c < -1 + 1e-12:
        return np.diag([1.0, -1.0, -1.0])  # half turn about the x axis
    v = np.cross(u, z)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)
