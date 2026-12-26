"""What is waiting in a scan library's inbox, and whether each item is ready.

An item is a video file or a folder of photos. A text file with the same
name carries notes about it: who shot it, what it is, tape distances.

Files in a synced folder can appear before they have finished arriving. An
item is ready only once it has sat unchanged for a quiet period.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .frames import MIN_FRAMES
from .scale import parse_dist

QUIET_SECONDS = 60.0
# A folder of photos is filled one photo at a time, often from a phone, with
# pauses a single file never has. It must sit unchanged this many times longer.
FOLDER_QUIET_FACTOR = 5

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}
ARRIVING_SUFFIXES = {".tmp", ".part", ".crdownload", ".partial"}
PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png"}
HEIC_SUFFIXES = {".heic", ".heif"}
CARRIED = ("attempts", "filing")  # marks the library keeps on an item between passes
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


def _remembered(state, name: str) -> dict | None:
    """What an earlier pass recorded for this item, or None when it is missing or nonsense."""
    entry = state.get(name) if isinstance(state, dict) else None
    if not isinstance(entry, dict):
        return None
    size, seen = entry.get("size"), entry.get("first_seen")
    if isinstance(size, bool) or not isinstance(size, int):
        return None
    if isinstance(seen, bool) or not isinstance(seen, (int, float)) or not math.isfinite(seen):
        return None
    if not 0 <= seen <= 4_102_444_800:  # the year 2100; beyond it is not a date
        return None
    return entry


def _count_photos(folder: Path) -> tuple[int, int]:
    """How many JPEG or PNG photos, and how many HEIC ones, sit directly in a folder."""
    photos = heic = 0
    for child in folder.iterdir():
        if child.name.startswith(".") or not child.is_file():
            continue
        suffix = child.suffix.lower()
        photos += suffix in PHOTO_SUFFIXES
        heic += suffix in HEIC_SUFFIXES
    return photos, heic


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
        before = _remembered(state, path.name)
        is_dir = path.is_dir()
        suffix = path.suffix.lower()
        who, what = parse_name(path.name if is_dir else path.stem)
        item = Item(path=path, kind="unknown", who=who, what=what)
        item.received = float(before["first_seen"]) if before else now
        never_ready = False
        wait = quiet
        try:
            if not path.exists():
                continue  # it left the inbox while we were looking
            size, newest = _measure(path)
            if is_dir:
                item.kind = "photos"
                wait = quiet * FOLDER_QUIET_FACTOR
                photos, heic = _count_photos(path)
                if photos < MIN_FRAMES:
                    item.hold = (
                        f"folder has {photos} photo{'' if photos == 1 else 's'} so far; "
                        f"at least {MIN_FRAMES} are needed"
                    )
                    if heic:
                        item.hold += f" ({heic} HEIC photos are not read: send them as JPEG)"
                    never_ready = True
        except OSError as exc:
            # Something in it cannot be read. Say so on the page; never drop it from view.
            item.hold = f"could not be read ({exc.strerror or exc})"
            new_state[path.name] = {"size": before["size"] if before else -1, "first_seen": item.received}
            items.append(item)
            continue
        item.size = size

        if is_dir:
            pass
        elif suffix in VIDEO_SUFFIXES:
            item.kind = "video"
        elif suffix == ".txt":
            item.hold = "notes file with no footage yet"
            item.problems.append(item.hold)
            never_ready = True
        elif suffix in PHOTO_SUFFIXES | HEIC_SUFFIXES:
            item.hold = "a loose photo: put the photos together in one folder"
            never_ready = True
        elif suffix in ARRIVING_SUFFIXES:
            never_ready = True

        notes = notes_for.get(path)
        if notes is not None:
            item.notes = notes
            try:
                newest = max(newest, notes.stat().st_mtime)
                # utf-8-sig: Windows editors can put an invisible mark before the first line
                meta, item.problems = parse_notes(notes.read_text(encoding="utf-8-sig", errors="replace"))
            except OSError:
                meta, item.problems = {}, ["the notes file could not be read"]
            item.who = meta.get("who", item.who)
            item.what = meta.get("what", item.what)
            item.scan_kind = meta.get("kind", "room")
            item.dists = meta.get("dists", {})
            item.edge_cm = meta.get("edge_cm")

        unchanged = before is None or before.get("size") == size
        if newest > now:
            # Dated in the future: some clock is wrong, so the timestamp says nothing.
            # Go by what was seen instead: same size since an earlier pass, a quiet period ago.
            settled = before is not None and now - item.received >= wait
        else:
            settled = now - newest >= wait
        item.ready = not never_ready and unchanged and settled
        entry = {"size": size, "first_seen": item.received}
        if before is not None and unchanged:
            entry.update({k: before[k] for k in CARRIED if k in before})
        new_state[path.name] = entry
        items.append(item)
    return items, new_state
