"""The accuracy report: every number the scan can vouch for, and what it cannot.

The rule is that nothing is hidden or smoothed over. A check that could not
be made is listed as not checked, with the reason, instead of being left out.
"""

from __future__ import annotations

import platform
from dataclasses import asdict

import numpy as np

from . import __version__
from .coverage import CoverageResult, summarise
from .drift import DriftResult
from .frames import FrameSet
from .scale import ScaleResult
from .sfm import Solve

# Provisional thresholds, set for a visual tour. Measuring for furniture or
# building work would need tighter ones.
SCALE_PASS_PCT = 1.0
SCALE_MARGINAL_PCT = 3.0
PLACED_PASS_PCT = 90.0

SCALE_THRESHOLD = f"within {SCALE_PASS_PCT:g}% PASS, within {SCALE_MARGINAL_PCT:g}% MARGINAL, beyond WARN"
PLACED_THRESHOLD = f"at least {PLACED_PASS_PCT:g}% PASS, below WARN"
NO_THRESHOLD = "none set"


def mark_scale(error_pct: float) -> str:
    e = abs(error_pct)
    if e <= SCALE_PASS_PCT:
        return "PASS"
    return "MARGINAL" if e <= SCALE_MARGINAL_PCT else "WARN"


def mark_placed(placed_pct: float) -> str:
    return "PASS" if placed_pct >= PLACED_PASS_PCT else "WARN"


def _versions() -> dict:
    import cv2
    import pycolmap

    return {
        "roomscan": __version__,
        "pycolmap": pycolmap.__version__,
        "opencv": cv2.__version__,
        "numpy": np.__version__,
        "python": platform.python_version(),
    }


def _inputs(video_name, options, dists, edge_cm) -> dict:
    return {
        "video": video_name,
        "dists": {f"{a}-{b}": float(cm) for (a, b), cm in sorted(dists.items())},
        "edge_cm": edge_cm,
        "options": options,
    }


def _frames(frame_set: FrameSet | None, placed: int) -> dict | None:
    if frame_set is None:
        return None
    used = len(frame_set.names)
    return {
        "candidates": frame_set.candidates,
        "dropped_blurry": frame_set.dropped_blurry,
        "used": used,
        "placed": placed,
        "placed_pct": round(100.0 * placed / used, 1) if used else 0.0,
    }


def failure_report(*, video_name, options, dists, edge_cm, frame_set: FrameSet | None, message: str) -> dict:
    return {
        "status": "failed",
        "failure": message,
        "units": None,
        "inputs": _inputs(video_name, options, dists, edge_cm),
        "versions": _versions(),
        "frames": _frames(frame_set, 0),
    }


def build_report(
    *,
    video_name: str,
    options: dict,
    dists: dict[tuple[int, int], float],
    edge_cm: float | None,
    frame_set: FrameSet,
    closed: Solve,
    scale: ScaleResult,
    drift: DriftResult,
    coverage: CoverageResult,
    transform: tuple[float, np.ndarray, np.ndarray],
) -> dict:
    """Assemble the report. `drift` is in the closed solve's own units."""
    known = scale.factor is not None
    k = scale.factor if known else 1.0
    units = "cm" if known else "arbitrary"
    frames = _frames(frame_set, len(closed.names))

    def length(value):
        return None if value is None else float(value * k)

    drift_block = {
        "ends_placed": bool(drift.ends_placed),
        "units": units,
        "drift": length(drift.drift),
        "end_start_offset": length(drift.end_start_offset),
        "path_length": length(drift.path_length),
        "drift_pct_of_path": drift.drift_pct_of_path,
        "note": drift.note,
        "drift_cm": length(drift.drift) if known else None,
        "end_start_offset_cm": length(drift.end_start_offset) if known else None,
        "path_length_cm": length(drift.path_length) if known else None,
    }

    checks = [
        {
            "name": "frames placed",
            "value": f"{frames['placed']} of {frames['used']} ({frames['placed_pct']}%)",
            "mark": mark_placed(frames["placed_pct"]),
            "threshold": PLACED_THRESHOLD,
        },
        {
            "name": "single model",
            "value": "yes"
            if closed.n_models == 1
            else f"no: the solver split the footage into {closed.n_models} pieces and only the largest was used",
            "mark": "PASS" if closed.n_models == 1 else "WARN",
            "threshold": "one piece PASS, more WARN",
        },
    ]
    for c in scale.checks:
        checks.append(
            {
                "name": f"scale check {c['pair'][0]}-{c['pair'][1]}",
                "value": f"taped {c['measured_cm']:.1f} cm, scan says {c['computed_cm']:.1f} cm "
                f"({c['error_cm']:+.1f} cm, {c['error_pct']:+.2f}%)",
                "mark": mark_scale(c["error_pct"]),
                "threshold": SCALE_THRESHOLD,
            }
        )
    for e in scale.edge_checks:
        checks.append(
            {
                "name": f"marker {e['id']} edge",
                "value": f"ruler {e['measured_cm']:.1f} cm, scan says {e['computed_cm']:.1f} cm "
                f"({e['error_pct']:+.1f}%); short baseline, so a noisy check",
                "mark": "n/a",
                "threshold": NO_THRESHOLD,
            }
        )
    unit = "cm" if known else "units"
    if drift.drift is not None:
        drift_value = f"{drift_block['drift']:.1f} {unit} ({drift.drift_pct_of_path:.2f}% of the path walked)"
    else:
        drift_value = "not measured"
    checks += [
        {"name": "drift", "value": drift_value, "mark": "n/a", "threshold": NO_THRESHOLD},
        {
            "name": "end-to-start offset",
            "value": f"{drift_block['end_start_offset']:.1f} {unit} between the first and last "
            + ("camera positions" if drift.ends_placed else "placed frames (not the video's own first and last)"),
            "mark": "n/a",
            "threshold": NO_THRESHOLD,
        },
        {
            "name": "reprojection error",
            "value": f"{closed.reproj_error:.2f} px",
            "mark": "n/a",
            "threshold": NO_THRESHOLD,
        },
    ]

    s, R, t = transform
    scale_block = asdict(scale)
    scale_block["basis"] = list(scale.basis) if scale.basis else None
    scale_block["markers_rejected"] = {str(i): n for i, n in scale.markers_rejected.items()}
    return {
        "status": "ok",
        "failure": None,
        "units": units,
        "inputs": _inputs(video_name, options, dists, edge_cm),
        "versions": _versions(),
        "frames": frames,
        "reprojection_error_px": float(closed.reproj_error),
        "models_found": int(closed.n_models),
        "points": int(len(closed.points)),
        "scale": scale_block,
        "drift": drift_block,
        "coverage": {
            "filmed_fraction": float(coverage.filmed_fraction),
            "n_patches": coverage.n_bins,
            "not_filmed_summary": summarise(coverage.not_filmed),
            "few_points_summary": summarise(coverage.few_points),
            "not_filmed": [asdict(b) for b in coverage.not_filmed],
            "few_points": [asdict(b) for b in coverage.few_points],
        },
        "transform": {
            "note": "output = scale * rotation @ colmap + translation",
            "scale": float(s),
            "rotation": np.asarray(R, dtype=float).tolist(),
            "translation": np.asarray(t, dtype=float).tolist(),
        },
        "checks": checks,
        "thresholds_provisional": True,
    }


def not_checked_lines(report: dict) -> list[str]:
    """What this scan could not check, in plain language. Empty when every check ran."""
    scale = report["scale"]
    not_checked = []
    if scale["status"] == "unknown":
        not_checked.append("scale: no usable tape distance, so the scan is in arbitrary units")
    elif scale["status"] == "no_independent_check":
        not_checked.append(
            "scale accuracy: only one tape distance was usable, so there is no independent check on the scale"
        )
    for u in scale["unused"]:
        a, b = u["pair"]
        not_checked.append(f"tape distance {a}-{b} was not used: {u['reason']}")
    for marker_id, n in scale["markers_rejected"].items():
        not_checked.append(f"marker {marker_id} was seen in only {n} frame(s), too few to locate")
    if scale["status"] != "unknown" and not scale["edge_checks"]:
        not_checked.append("marker edge length: no --edge measurement was given")
    if report["drift"]["drift"] is None:
        not_checked.append(report["drift"]["note"])
    if not report["drift"].get("ends_placed", True):
        not_checked.append(
            "the video's own first or last frame was not placed by the solver, so the end-to-start offset "
            "and the words 'starting view' refer to the first and last frames that were placed"
        )
    return not_checked


def render_text(report: dict) -> str:
    """The report in plain language. Works on a report read back from JSON."""
    video = report["inputs"]["video"]
    if report["status"] == "failed":
        lines = [
            f"roomscan report: {video}",
            "COULD NOT RECONSTRUCT: no scan was produced.",
            "",
            f"Reason: {report['failure']}",
        ]
        if report.get("frames"):
            f = report["frames"]
            lines.append(f"Frames: {f['used']} used, {f['dropped_blurry']} dropped as blurry.")
        lines += [
            "",
            "What usually helps: more light, slower movement, and keeping textured",
            "things (furniture, pictures, shelves) in view instead of bare walls.",
        ]
        return "\n".join(lines) + "\n"

    marks = [c["mark"] for c in report["checks"]]
    lines = [
        f"roomscan report: {video}",
        f"Overall: {marks.count('PASS')} PASS, {marks.count('MARGINAL')} MARGINAL, {marks.count('WARN')} WARN",
    ]
    lines.append("SCALE UNKNOWN: lengths below are not real units." if report["units"] != "cm" else "")

    f = report["frames"]
    lines += [
        f"Frames: {f['used']} used ({f['dropped_blurry']} dropped as blurry), {f['placed']} placed by the solver.",
        f"Points in room.ply: {report['points']:,}",
        "",
        "Checks (thresholds are provisional, set for a visual tour)",
    ]
    for c in report["checks"]:
        lines.append(f"  [{c['mark']:>8}] {c['name']}: {c['value']}")
        if c["mark"] != "n/a":
            lines.append(f"             threshold: {c['threshold']}")

    scale = report["scale"]
    if scale["basis"]:
        a, b = scale["basis"]
        lines += ["", f"Scale was set from the tape distance between markers {a} and {b}."]
    for q in scale.get("marker_quality", []):
        n = q["outlier_frames"]
        ignored = f" ({n} disagreeing frame{'s' if n != 1 else ''} ignored)" if n else ""
        lines.append(
            f"  marker {q['id']}: located from {q['frames']} frames{ignored}, fit error {q['residual_px']:.2f} px"
        )

    cov = report["coverage"]
    lines += ["", f"Coverage: {cov['filmed_fraction'] * 100:.0f}% of all directions from the camera path were filmed."]
    lines.append("Not filmed (the camera never pointed here; film it to fix)")
    lines += [f"  - {line}" for line in cov["not_filmed_summary"]] or ["  - nothing"]
    lines.append("Filmed but few points (plain or shiny surfaces; filming again will not help)")
    lines += [f"  - {line}" for line in cov["few_points_summary"]] or ["  - nothing"]

    not_checked = not_checked_lines(report)
    lines += ["", "Not checked"]
    lines += [f"  - {line}" for line in not_checked] or ["  - nothing: every check ran"]
    lines += ["", f"Drift detail: {report['drift']['note']}"] if report["drift"]["drift"] is not None else []
    return "\n".join(lines) + "\n"
