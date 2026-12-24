"""Real-world scale from tape-measured distances between markers.

A video has no built-in scale. The longest tape distance between two located
markers sets it, because a long baseline is far less sensitive to
millimetre errors than a marker's own edge. Every other tape distance is
then an independent check on the scan's accuracy.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .markers import Marker


def parse_dist(text: str) -> tuple[tuple[int, int], float]:
    """Parse "A-B=CM" (for example "0-1=260.2") into ((A, B) sorted, cm)."""
    try:
        pair, value = text.split("=")
        a, b = pair.strip().split("-")
        a, b, cm = int(a), int(b), float(value)
    except ValueError:
        raise ValueError(f"'{text}' is not of the form A-B=CM, for example 0-1=260.5") from None
    if a < 0 or b < 0:
        raise ValueError(f"'{text}': marker ids cannot be negative")
    if a == b:
        raise ValueError(f"'{text}': a distance needs two different markers")
    if not math.isfinite(cm) or cm <= 0:
        raise ValueError(f"'{text}': the distance must be a positive number of centimetres")
    return (min(a, b), max(a, b)), cm


@dataclass
class ScaleResult:
    status: str  # "ok", "no_independent_check" or "unknown"
    factor: float | None  # centimetres per solve unit
    basis: tuple[int, int] | None  # the marker pair whose tape distance set the scale
    checks: list[dict] = field(default_factory=list)
    edge_checks: list[dict] = field(default_factory=list)
    unused: list[dict] = field(default_factory=list)
    markers_found: list[int] = field(default_factory=list)
    markers_rejected: dict[int, int] = field(default_factory=dict)
    marker_quality: list[dict] = field(default_factory=list)  # how well each marker was located


def _why_missing(ids: list[int], seen: dict[int, int]) -> str:
    parts = []
    for i in ids:
        if seen.get(i, 0) > 0:
            n = seen[i]
            parts.append(f"marker {i} seen in only {n} frame{'s' if n != 1 else ''}" if n < 3 else
                         f"marker {i} seen in {n} frames that do not agree on where it is")
        else:
            parts.append(f"marker {i}")
    never = [p for p in parts if "seen" not in p]
    rarely = [p for p in parts if "seen" in p]
    out = list(rarely)
    if never:
        out.append(" and ".join(never) + " not found")
    return "; ".join(out)


def compute_scale(
    found: dict[int, Marker],
    seen: dict[int, int],
    dists: dict[tuple[int, int], float],
    edge_cm: float | None,
) -> ScaleResult:
    usable, unused = {}, []
    for pair in sorted(dists):
        missing = [i for i in pair if i not in found]
        if missing:
            unused.append({"pair": list(pair), "reason": _why_missing(missing, seen)})
        else:
            usable[pair] = dists[pair]

    result = ScaleResult(
        status="unknown",
        factor=None,
        basis=None,
        unused=unused,
        markers_found=sorted(found),
        markers_rejected={i: n for i, n in sorted(seen.items()) if i not in found},
        marker_quality=[
            {
                "id": i,
                "frames": found[i].n_frames,
                "outlier_frames": found[i].n_outliers,
                "residual_px": round(float(found[i].residual_px), 3),
            }
            for i in sorted(found)
        ],
    )
    if not usable:
        return result

    def units(pair):
        return float(np.linalg.norm(found[pair[0]].centre - found[pair[1]].centre))

    basis = max(usable, key=usable.get)
    factor = usable[basis] / units(basis)
    result.basis, result.factor = basis, factor
    for pair, measured in usable.items():
        if pair == basis:
            continue
        computed = factor * units(pair)
        result.checks.append(
            {
                "pair": list(pair),
                "measured_cm": measured,
                "computed_cm": computed,
                "error_cm": computed - measured,
                "error_pct": (computed - measured) / measured * 100,
            }
        )
    if edge_cm is not None:
        for marker_id in sorted(found):
            computed = factor * found[marker_id].edge
            result.edge_checks.append(
                {
                    "id": marker_id,
                    "measured_cm": edge_cm,
                    "computed_cm": computed,
                    "error_pct": (computed - edge_cm) / edge_cm * 100,
                }
            )
    result.status = "ok" if result.checks else "no_independent_check"
    return result
