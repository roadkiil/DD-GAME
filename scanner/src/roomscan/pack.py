"""Turn a finished scan folder into a package someone else can build on.

A package is the scan's own outputs plus three files: `pack.json` (the
headline facts, for programs and for the library page), `AI-BRIEFING.md`
(the same facts written for an AI or a person reading it cold), and a
thumbnail. Everything about accuracy is copied from the scan's report.
Nothing here re-judges it.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from .report import not_checked_lines

PACK_VERSION = 1
THUMB_SIDE = 320

# Every file a package can hold, in the order a reader should meet them.
FILE_NOTES = {
    "AI-BRIEFING.md": "Start here. What this scan is and how far to trust it.",
    "pack.json": "The headline facts from the briefing, for programs.",
    "viewer.html": "The scan as a 3D page. Opens in any browser; drag to turn it.",
    "room.ply": "The scan as a coloured point cloud (binary PLY: x y z, then red green blue).",
    "report.txt": "The full accuracy report in plain language.",
    "report.json": "The full accuracy report for programs, with every coverage patch and the "
    "transform from the solver's frame to this scan's frame.",
    "colmap/images": "The frames the scan was built from, numbered in order.",
    "colmap/sparse/0": "Where the camera was for each frame, and the lens model, in COLMAP's format. "
    "These are in the solver's own frame and units; report.json holds the transform.",
    "source": "The original footage exactly as it was sent, and its notes file if there was one.",
    "thumb.jpg": "A small frame from the middle of the footage.",
}
WRITTEN_HERE = ("AI-BRIEFING.md", "pack.json")


def _stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds).astimezone().isoformat(timespec="seconds")


def _frame_files(pack_dir: Path) -> list[Path]:
    images = Path(pack_dir) / "colmap" / "images"
    return sorted(p for p in images.iterdir() if p.is_file()) if images.is_dir() else []


def build_manifest(
    *, item_meta: dict, report: dict | None, failure: str | None, received: float, scanned: float, pack_dir: Path
) -> dict:
    """The facts for pack.json. `report` is the scan's report, or None when there is none."""
    pack_dir = Path(pack_dir)
    ok = report is not None and report.get("status") == "ok"
    if report is not None and not ok:
        failure = report.get("failure") or failure
    marks = None
    if ok:
        found = [c["mark"] for c in report["checks"]]
        marks = {"pass": found.count("PASS"), "marginal": found.count("MARGINAL"), "warn": found.count("WARN")}
    frames = (report or {}).get("frames") or {}
    files = []
    for path, what in FILE_NOTES.items():
        will_exist = path in WRITTEN_HERE or (path == "thumb.jpg" and bool(_frame_files(pack_dir)))
        if will_exist or (pack_dir / path).exists():
            files.append({"path": path, "what": what})
    return {
        "pack_version": PACK_VERSION,
        "who": item_meta["who"],
        "what": item_meta["what"],
        "kind": item_meta["kind"],
        "source": {"name": item_meta["source_name"], "type": item_meta["source_type"]},
        "received": _stamp(received),
        "scanned": _stamp(scanned),
        "status": "ok" if ok else "failed",
        "failure": None if ok else (failure or "the scan did not finish"),
        "units": report.get("units") if ok else None,
        "marks": marks,
        "frames_placed": frames.get("placed"),
        "frames_total": frames.get("used"),
        "points": report.get("points") if ok else None,
        "scale_status": report["scale"]["status"] if ok else None,
        "problems": list(item_meta.get("problems") or []),
        "files": files,
    }


def render_briefing(manifest: dict, report: dict | None) -> str:
    """The briefing, as Markdown. Written to be read with no other context."""
    m = manifest
    source = "a folder of photos" if m["source"]["type"] == "photos" else "a video"
    lines = [
        f"# Scan briefing: {m['what']}",
        "",
        f"{m['who']} scanned \"{m['what']}\" (sent as: {m['kind']}) from {source}, `{m['source']['name']}`. "
        f"Received {m['received']}, scanned {m['scanned']}.",
        "",
        "This file is for whoever builds on this scan, a person or an AI. Read it before using any "
        "other file here. Every mark and number below is copied from `report.txt`.",
    ]
    files = ["", "## Files", ""] + [f"- `{f['path']}`: {f['what']}" for f in m["files"]]
    problems = []
    if m["problems"]:
        problems = ["", "## Problems with the notes file", "", "These lines were ignored:", ""]
        problems += [f"- {p}" for p in m["problems"]]

    if m["status"] != "ok":
        lines += [
            "",
            "## FAILED: there is no scan in this package",
            "",
            f"Reason: {m['failure']}",
            "",
            "Only the original footage is here. Nothing can be built from this package as it stands. "
            "To try again, move the footage from `source` back into the library's inbox.",
        ]
        return "\n".join(lines + files + problems) + "\n"

    marks = m["marks"]
    scale = report["scale"]
    trust = [
        "",
        "## Trust",
        "",
        f"- Overall: {marks['pass']} PASS, {marks['marginal']} MARGINAL, {marks['warn']} WARN. "
        "The thresholds are provisional and were set for looking at a scan, not for measuring from it.",
    ]
    if m["units"] != "cm":
        trust.append(
            "- SCALE UNKNOWN: no usable tape distance was given, so every length here is in arbitrary "
            "units. Shapes and proportions hold; sizes do not. Do not take measurements from this scan."
        )
    elif scale["status"] == "no_independent_check":
        trust.append(
            "- Scale is in centimetres but UNCHECKED: only one tape distance was usable, so nothing "
            "confirms it. Treat sizes as approximate."
        )
    else:
        scale_marks = [c["mark"] for c in report["checks"] if c["name"].startswith("scale check")]
        if "WARN" in scale_marks:
            trust.append(
                "- Scale is in centimetres, but a second tape distance DISAGREES with it (WARN, see Checks). "
                "Do not take measurements from this scan."
            )
        elif "MARGINAL" in scale_marks:
            trust.append(
                "- Scale is in centimetres. Its check against a second tape distance was MARGINAL "
                "(see Checks). Treat sizes as approximate."
            )
        else:
            trust.append("- Scale is in centimetres and agreed with a second tape distance (see Checks).")
    if m["kind"] == "object":
        trust.append(
            "- This was sent as a scan of an OBJECT. The 'Not filmed' and 'Filmed but few points' lists "
            "below come from a check that assumes a room filmed from inside, so ignore them for this scan."
        )
    trust.append(
        f"- The point cloud is sparse ({m['points']:,} points from {m['frames_placed']} of "
        f"{m['frames_total']} frames). It marks where surfaces are; it is not a surface or a mesh. "
        "Use the frames and camera positions to build one."
    )

    axes = [
        "",
        "## Axes and units",
        "",
        "- Z is up. +X is the horizontal direction the first frame looks. The origin is the middle of the camera path.",
        f"- Units: {'centimetres' if m['units'] == 'cm' else 'arbitrary (scale unknown)'}."
        + (" In Blender, import `room.ply` with scale 0.01 to get metres." if m["units"] == "cm" else ""),
        "- `colmap/sparse/0` is NOT in this frame: apply the transform in `report.json` to get here.",
    ]
    checks = ["", "## Checks", ""] + [f"- [{c['mark']}] {c['name']}: {c['value']}" for c in report["checks"]]
    cov = report["coverage"]
    coverage = ["", "## Not filmed", "", "The camera never pointed here. Filming it would fix it.", ""]
    coverage += [f"- {line}" for line in cov["not_filmed_summary"]] or ["- nothing"]
    coverage += ["", "## Filmed but few points", "", "Plain or shiny surfaces. Filming again will not help.", ""]
    coverage += [f"- {line}" for line in cov["few_points_summary"]] or ["- nothing"]
    unchecked = not_checked_lines(report)
    not_checked = ["", "## Not checked", ""] + ([f"- {line}" for line in unchecked] or ["- nothing: every check ran"])
    return "\n".join(lines + trust + files + axes + checks + coverage + not_checked + problems) + "\n"


def _write_thumb(pack_dir: Path) -> None:
    frames = _frame_files(pack_dir)
    if not frames:
        return
    data = np.fromfile(str(frames[len(frames) // 2]), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if image is None:
        return
    h, w = image.shape[:2]
    k = THUMB_SIDE / max(h, w)
    image = cv2.resize(image, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if ok:
        encoded.tofile(str(Path(pack_dir) / "thumb.jpg"))


def write_pack(pack_dir: Path, manifest: dict, report: dict | None) -> None:
    """Write the thumbnail, pack.json and the briefing into a scan folder."""
    pack_dir = Path(pack_dir)
    _write_thumb(pack_dir)
    (pack_dir / "pack.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    (pack_dir / "AI-BRIEFING.md").write_text(render_briefing(manifest, report), encoding="utf-8")
