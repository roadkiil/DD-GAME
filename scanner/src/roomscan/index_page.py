"""The library page: one self-contained HTML file listing every scan.

It is built only from each package's pack.json and from what is waiting in
the inbox. It never opens a report and never judges a scan itself.
"""

from __future__ import annotations

import json
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import quote

CSS = """
:root{color-scheme:light dark;--line:#8884;--dim:#777;--bad:#c0392b;--good:#1e8449;--mid:#b9770e}
*{box-sizing:border-box}
body{margin:0 auto;max-width:860px;padding:16px;font:16px/1.45 system-ui,sans-serif;overflow-wrap:anywhere}
h1{margin:0;font-size:26px}h2{margin:28px 0 6px;font-size:15px;text-transform:uppercase;letter-spacing:.06em;color:var(--dim)}
.sub{margin:2px 0 0;color:var(--dim)}
.scan,.wait{display:flex;gap:12px;align-items:flex-start;padding:12px 0;border-top:1px solid var(--line)}
.pic{flex:0 0 96px;width:96px;height:72px;border-radius:6px;background:#8882;overflow:hidden}
.pic img{display:block;width:96px;height:72px}
.body{flex:1;min-width:0}
.name{font-weight:600}.meta{color:var(--dim);font-size:14px}
.tag{font-size:12px;border:1px solid var(--line);border-radius:4px;padding:0 5px;margin-left:6px;font-weight:400}
.pass{color:var(--good)}.marginal{color:var(--mid)}.warn,.bad{color:var(--bad);font-weight:600}
.links a{display:inline-block;margin:4px 14px 0 0;padding:4px 0}
.empty{padding:24px 0;color:var(--dim)}
"""


def _text(value, fallback: str = "") -> str:
    """Anything from a pack.json, as escaped text. A hand-edited file can hold any type."""
    if value is None or isinstance(value, (dict, list)):
        return escape(fallback)
    return escape(str(value))


def _when(stamp) -> tuple[float, str]:
    """A manifest time as (sortable seconds, 'D Mon YYYY')."""
    try:
        d = datetime.fromisoformat(stamp)
        return d.timestamp(), f"{d.day} {d:%b %Y}"
    except (TypeError, ValueError):
        return 0.0, ""


def load_packs(library: Path) -> list[dict]:
    """Every package folder in the library, newest first. Unreadable ones are listed first, not hidden."""
    library = Path(library)
    if not library.is_dir():
        return []
    packs = []
    for folder in sorted(library.iterdir(), key=lambda p: p.name):
        if not folder.is_dir() or folder.name.startswith(".") or folder.name.endswith(".partial"):
            continue
        manifest = folder / "pack.json"
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("status") not in ("ok", "failed"):
                raise ValueError("pack.json does not describe a scan")
        except FileNotFoundError:
            data = {"status": "unreadable", "failure": "pack.json is missing"}
        except (OSError, ValueError) as exc:
            data = {"status": "unreadable", "failure": f"pack.json could not be read ({exc})"}
        data["folder"] = folder.name
        packs.append(data)
    return _ordered(packs)


def _ordered(packs: list[dict]) -> list[dict]:
    """Unreadable packages first, so they are noticed, then newest received first."""
    return sorted(
        packs,
        key=lambda p: (p.get("status") != "unreadable", -_when(p.get("received"))[0], str(p.get("folder", ""))),
    )


def _files(pack: dict) -> set[str]:
    files = pack.get("files")
    if not isinstance(files, list):
        return set()
    return {f["path"] for f in files if isinstance(f, dict) and isinstance(f.get("path"), str)}


def _scan_row(pack: dict) -> str:
    folder = str(pack.get("folder", ""))
    base = "library/" + quote(folder, safe="")
    files = _files(pack)
    status = pack.get("status")

    links = []
    for path, label in (("viewer.html", "view"), ("report.txt", "report"), ("AI-BRIEFING.md", "briefing")):
        if path in files and status != "unreadable":
            links.append(f'<a href="{base}/{path}">{label}</a>')
    picture = (
        f'<img src="{base}/thumb.jpg" alt="" loading="lazy">' if "thumb.jpg" in files and status == "ok" else ""
    )

    if status == "unreadable":
        name = f'<span class="name">{escape(folder)}</span>'
        meta = ""
        result = f'<span class="bad">UNREADABLE: {_text(pack.get("failure"), "unknown reason")}</span>'
    else:
        tag = '<span class="tag">object</span>' if pack.get("kind") == "object" else ""
        name = f'<span class="name">{_text(pack.get("what"), "unnamed")}</span>{tag}'
        meta = f'{_when(pack.get("received"))[1]} · {_text(pack.get("who"), "unknown")}'
        if status == "failed":
            result = f'<span class="bad">FAILED: {_text(pack.get("failure"), "unknown reason")}</span>'
        else:
            marks = pack.get("marks") if isinstance(pack.get("marks"), dict) else {}
            parts = []
            for key in ("pass", "marginal", "warn"):
                count = marks.get(key)
                if isinstance(count, int) and (count or key != "marginal"):
                    parts.append(f'<span class="{key if count else ""}">{count} {key}</span>')
            if pack.get("units") != "cm":
                parts.append('<span class="marginal">scale unknown</span>')
            elif pack.get("scale_status") == "no_independent_check":
                parts.append('<span class="marginal">scale unchecked</span>')
            result = " · ".join(parts) or "no marks recorded"
    return (
        f'<div class="scan"><div class="pic">{picture}</div><div class="body">'
        f'<div>{name}</div><div class="meta">{meta}</div><div>{result}</div>'
        f'<div class="links">{"".join(links)}</div></div></div>'
    )


def _wait_row(item) -> str:
    if item.hold:
        state = item.hold
    elif item.ready:
        state = "received, waiting to be scanned"
    else:
        state = "received, still arriving"
    seen = datetime.fromtimestamp(item.received)
    return (
        f'<div class="wait"><div class="body"><div><span class="name">{escape(str(item.what))}</span></div>'
        f'<div class="meta">{seen.day} {seen:%b %Y, %H:%M} · {escape(str(item.who))} · '
        f'{escape(item.path.name)}</div><div>{escape(state)}</div></div></div>'
    )


def render_index(packs: list[dict], waiting: list, now: float) -> str:
    """The whole page as a string."""
    packs = _ordered(packs)
    scans = sum(1 for p in packs if p.get("status") == "ok")
    failed = sum(1 for p in packs if p.get("status") == "failed")
    unreadable = sum(1 for p in packs if p.get("status") == "unreadable")
    stamp = datetime.fromtimestamp(now)
    counts = [f"{scans} scan{'' if scans == 1 else 's'}"]
    if failed:
        counts.append(f"{failed} failed")
    if unreadable:
        counts.append(f"{unreadable} unreadable")
    if waiting:
        counts.append(f"{len(waiting)} waiting")
    counts.append(f"updated {stamp.day} {stamp:%b %Y, %H:%M}")

    body = [f"<h1>VLPS scans</h1><p class=\"sub\">{' · '.join(counts)}</p>"]
    if waiting:
        body.append("<h2>Waiting</h2>" + "".join(_wait_row(i) for i in waiting))
    if packs:
        body.append("<h2>Scans</h2>" + "".join(_scan_row(p) for p in packs))
    if not packs and not waiting:
        body.append(
            '<p class="empty">No scans yet. To send one, put a video or a folder of photos into the '
            "<b>inbox</b> folder next to this page, named like <b>Sam - garage.mp4</b>. It will show "
            "up here as received, then as a scan once it has been processed.</p>"
        )
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>VLPS scans</title><style>{CSS}</style></head><body>\n"
        + "\n".join(body)
        + "\n</body></html>\n"
    )


def write_index(folder: Path, waiting: list, now: float) -> Path:
    """Rebuild FOLDER/index.html from FOLDER/library and what is waiting."""
    folder = Path(folder)
    out = folder / "index.html"
    out.write_text(render_index(load_packs(folder / "library"), waiting, now), encoding="utf-8")
    return out
