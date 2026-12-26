"""Command line: `roomscan scan`, `roomscan markers` and `roomscan library`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__

EXIT_OK, EXIT_BAD_INPUT, EXIT_NO_RECONSTRUCTION = 0, 2, 3


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="roomscan", description="Phone video in, measured 3D room scan out.")
    parser.add_argument("--version", action="version", version=f"roomscan {__version__}")
    sub = parser.add_subparsers(dest="command")

    scan = sub.add_parser("scan", help="turn a walkthrough video into a scan and an accuracy report")
    scan.add_argument("video", type=Path, help="the walkthrough video")
    scan.add_argument("--out", type=Path, required=True, help="folder to write the scan into")
    scan.add_argument("--dist", action="append", default=[], metavar="A-B=CM",
                      help="tape distance between the centres of markers A and B, e.g. 0-1=260.5 (repeatable)")
    scan.add_argument("--edge", type=float, default=None, metavar="CM",
                      help="a printed marker's black edge, measured with a ruler")
    scan.add_argument("--fps", type=float, default=3.0, help="frames to take per second of video (default 3)")
    scan.add_argument("--max-frames", type=int, default=400, help="most frames to use (default 400)")
    scan.add_argument("--max-side", type=int, default=1600, help="shrink frames to this long side (default 1600)")
    scan.add_argument("--focal-factor", type=float, default=0.8,
                      help="lens guess: focal length / frame long side. 0.8 suits a phone's main camera (default)")
    scan.add_argument("--skip-drift", action="store_true", help="skip the second solve; drift is then not measured")

    markers = sub.add_parser("markers", help="write the three printable marker pages")
    markers.add_argument("--out", type=Path, required=True, help="folder to write the PNG pages into")

    library = sub.add_parser(
        "library", help="scan whatever is waiting in a shared folder's inbox and rebuild its page"
    )
    library.add_argument("folder", type=Path, help="the shared folder (it gets inbox/, library/ and index.html)")
    library.add_argument("--watch", action="store_true", help="keep checking the inbox until stopped with Ctrl-C")
    library.add_argument("--every", type=float, default=30.0, metavar="SECONDS",
                         help="with --watch, how often to check the inbox (default 30)")
    library.add_argument("--quiet-seconds", type=float, default=60.0, metavar="SECONDS",
                         help="how long footage must sit unchanged before it is scanned (default 60)")
    return parser


def _error(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return EXIT_BAD_INPUT


def _library(args) -> int:
    if args.folder.exists() and not args.folder.is_dir():
        return _error(f"{args.folder} is a file; give the shared folder")
    for name in ("every", "quiet_seconds"):
        if not getattr(args, name) > 0:
            return _error(f"--{name.replace('_', '-')} must be greater than zero")

    from . import library

    page = args.folder / "index.html"
    if args.watch:
        print(f"Watching {args.folder / 'inbox'}, checking every {args.every:g} seconds. Stop with Ctrl-C.")
        print(f"The page listing every scan is {page}")
        try:
            library.watch(args.folder, every=args.every, quiet=args.quiet_seconds)
        except KeyboardInterrupt:
            print("Stopped. Anything half-scanned will be started again next time.")
        return EXIT_OK
    try:
        result = library.run_pass(args.folder, quiet=args.quiet_seconds)
    except OSError as exc:
        return _error(f"could not use {args.folder}: {exc}")
    print(
        f"{len(result['scanned'])} scanned, {len(result['failed'])} failed, "
        f"{len(result['waiting'])} waiting. Open {page} to see them."
    )
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    # A file name can hold characters the console cannot show (an emoji on an older
    # Windows console). Print those as escapes instead of stopping with an error.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse has already printed its message
        return int(exc.code or 0)
    if args.command is None:
        parser.print_help(sys.stderr)
        return EXIT_BAD_INPUT

    if args.command == "markers":
        from .markers import write_marker_pages

        for page in write_marker_pages(args.out):
            print(page)
        print("Print each page at 100% size (no fit-to-page), then measure one black edge with a ruler.")
        return EXIT_OK

    if args.command == "library":
        return _library(args)

    # check every input before anything slow starts
    from .scale import parse_dist

    dists = {}
    for text in args.dist:
        try:
            pair, cm = parse_dist(text)
        except ValueError as exc:
            return _error(str(exc))
        if pair in dists:
            return _error(f"the distance between markers {pair[0]} and {pair[1]} was given twice")
        dists[pair] = cm
    if args.edge is not None and not args.edge > 0:
        return _error("--edge must be a positive number of centimetres")
    for name in ("fps", "max_frames", "max_side", "focal_factor"):
        if not getattr(args, name) > 0:
            return _error(f"--{name.replace('_', '-')} must be greater than zero")

    from . import frames, pipeline

    opts = pipeline.ScanOptions(
        video=args.video, out=args.out, dists=dists, edge_cm=args.edge, fps=args.fps,
        max_frames=args.max_frames, max_side=args.max_side, skip_drift=args.skip_drift,
        focal_factor=args.focal_factor,
    )
    try:
        report = pipeline.run_scan(opts)
    except frames.VideoError as exc:
        return _error(str(exc))
    if report["status"] != "ok":
        print(f"error: could not reconstruct: {report['failure']}", file=sys.stderr)
        print(f"A failure report was written to {args.out / 'report.txt'}", file=sys.stderr)
        return EXIT_NO_RECONSTRUCTION

    print()
    print((args.out / "report.txt").read_text(encoding="utf-8"))
    print(f"Outputs are in {args.out}. Open viewer.html to look at the scan.")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
