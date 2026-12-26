"""What is waiting in a scan library's inbox, and whether each item is ready.

An item is a video file or a folder of photos. A text file with the same
name carries notes about it: who shot it, what it is, tape distances.

Files in a synced folder can appear before they have finished arriving. An
item is ready only once it has sat unchanged for a quiet period.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .scale import parse_dist

QUIET_SECONDS = 60.0

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}
ARRIVING_SUFFIXES = {".tmp", ".part", ".crdownload", ".partial"}
SKIPPED_NAMES = {"desktop.ini", "thumbs.db"}
KINDS = ("room", "object")


@dataclass
class Item:
    path: Path
    kind: str  # "video", "photos" or "unknown"
    who: str
    what: str
    scan_kind: str = "room"  # "room" or "object"
    dists: dict = field(default_factory=dict)
    edge_cm: float | None = None
    notes: Path | None = None
    problems: list[str] = field(default_factory=list)
    received: float = 0.0  # when it was first seen in the inbox, epoch seconds
    ready: bool = False
    size: int = 0
    hold: str | None = None  # why it is being held back, when it is not simply still arriving


def slug(text: str) -> str:
    """A short name that is safe as a folder name on any system."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-") or "unnamed"


def parse_name(stem: str) -> tuple[str, str]:
    """`Sam - garage` is (who, what). Anything else is ("unknown", the name)."""
    who, sep, what = stem.partition(" - ")
    if sep and who.strip() and what.strip():
        return who.strip(), what.strip()
    return "unknown", stem.strip() or "unnamed"


def parse_notes(text: str) -> tuple[dict, list[str]]:
    """Read a notes file. Returns (the fields it set, lines that were not understood)."""
    meta: dict = {}
    problems: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue

        def bad(reason: str = "") -> None:
            problems.append(f"line {number} not understood: {line}" + (f" ({reason})" if reason else ""))

        key, sep, value = line.partition("=")
        key, value = key.strip().lower(), value.strip()
        if not sep or not value:
            bad()
        elif key in ("who", "what"):
            meta[key] = value
        elif key == "kind":
            if value.lower() in KINDS:
                meta["kind"] = value.lower()
            else:
                bad("kind must be room or object")
        elif key == "edge":
            try:
                edge = float(value)
            except ValueError:
                edge = float("nan")
            if edge > 0 and edge != float("inf"):
                meta["edge_cm"] = edge
            else:
                bad("edge must be a positive number of centimetres")
        elif key.startswith("dist"):
            try:
                pair, cm = parse_dist(f"{key[4:].strip()}={value}")
            except ValueError as exc:
                bad(str(exc))
                continue
            if pair in meta.setdefault("dists", {}):
                bad("this distance was already given")
            else:
                meta["dists"][pair] = cm
        else:
            bad()
    if meta.get("dists") == {}:
        del meta["dists"]
    return meta, problems


def _measure(path: Path) -> tuple[int, float]:
    """Total size in bytes and the newest modified time of a file or folder."""
    if path.is_dir():
        size, newest = 0, path.stat().st_mtime
        for child in path.rglob("*"):
            stat = child.stat()
            newest = max(newest, stat.st_mtime)
            if child.is_file():
                size += stat.st_size
        return size, newest
    stat = path.stat()
    return stat.st_size, stat.st_mtime


def list_items(
    inbox: Path, state: dict, now: float, quiet: float = QUIET_SECONDS
) -> tuple[list[Item], dict]:
    """Everything in the inbox, sorted by name, and the state to carry to the next pass.

    `state` is what the previous pass returned: each item's size and when it
    was first seen. It is how a file that is still growing is told from one
    that has finished arriving.
    """
    inbox = Path(inbox)
    if not inbox.is_dir():
        return [], {}
    entries = [
        p for p in sorted(inbox.iterdir(), key=lambda p: p.name)
        if not p.name.startswith(".") and p.name.lower() not in SKIPPED_NAMES
    ]
    footage = {
        (p.name if p.is_dir() else p.stem): p
        for p in entries
        if p.is_dir() or p.suffix.lower() in VIDEO_SUFFIXES
    }
    notes_for = {
        footage[p.stem]: p
        for p in entries
        if p.is_file() and p.suffix.lower() == ".txt" and p.stem in footage and footage[p.stem] != p
    }

    items: list[Item] = []
    new_state: dict = {}
    for path in entries:
        if path in notes_for.values():
            continue
        try:
            size, newest = _measure(path)
        except OSError:
            continue  # it vanished while we were looking; the next pass will see what is there
        is_dir = path.is_dir()
        suffix = path.suffix.lower()
        who, what = parse_name(path.name if is_dir else path.stem)
        item = Item(path=path, kind="unknown", who=who, what=what, size=size)
        never_ready = False
        if is_dir:
            item.kind = "photos"
        elif suffix in VIDEO_SUFFIXES:
            item.kind = "video"
        elif suffix == ".txt":
            item.hold = "notes file with no footage yet"
            item.problems.append(item.hold)
            never_ready = True
        elif suffix in ARRIVING_SUFFIXES:
            never_ready = True

        notes = notes_for.get(path)
        if notes is not None:
            item.notes = notes
            try:
                newest = max(newest, notes.stat().st_mtime)
                meta, item.problems = parse_notes(notes.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                meta, item.problems = {}, ["the notes file could not be read"]
            item.who = meta.get("who", item.who)
            item.what = meta.get("what", item.what)
            item.scan_kind = meta.get("kind", "room")
            item.dists = meta.get("dists", {})
            item.edge_cm = meta.get("edge_cm")

        before = state.get(path.name) if isinstance(state.get(path.name), dict) else None
        item.received = float(before["first_seen"]) if before and "first_seen" in before else now
        unchanged = before is None or before.get("size") == size
        if newest > now:
            # Dated in the future: some clock is wrong, so the timestamp says nothing.
            # Go by what was seen instead: same size since an earlier pass, a quiet period ago.
            settled = before is not None and now - item.received >= quiet
        else:
            settled = now - newest >= quiet
        item.ready = not never_ready and unchanged and settled
        new_state[path.name] = {"size": size, "first_seen": item.received}
        items.append(item)
    return items, new_state
