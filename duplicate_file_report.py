"""Read-only, deterministic duplicate-file reporting."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import TextIO

__version__ = "0.1.0"
CHUNK_SIZE = 1024 * 1024


def display_path(path: Path) -> str:
    """Return a terminal-safe, deterministic representation of a filesystem path."""
    return os.fsencode(path).decode("utf-8", errors="backslashreplace")


def _error(path: Path, action: str, exc: OSError) -> str:
    return f"{action} {display_path(path)}: {exc.strerror or exc}"


def discover_files(root: Path) -> tuple[list[tuple[Path, int]], list[str]]:
    """Find regular non-symlink files below *root*, without entering .git."""
    files: list[tuple[Path, int]] = []
    errors: list[str] = []
    pending = [root]

    while pending:
        directory = pending.pop()
        descriptor: int | None = None
        try:
            flags = os.O_RDONLY
            if hasattr(os, "O_DIRECTORY"):
                flags |= os.O_DIRECTORY
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            descriptor = os.open(directory, flags)
            if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
                errors.append(f"cannot scan {display_path(directory)}: no longer a directory")
                continue

            with os.scandir(descriptor) as entries:
                for entry in entries:
                    path = directory / entry.name
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError as exc:
                        errors.append(_error(path, "cannot stat", exc))
                        continue
                    if stat.S_ISLNK(info.st_mode):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        if entry.name != ".git":
                            pending.append(path)
                    elif stat.S_ISREG(info.st_mode):
                        files.append((path, info.st_size))
        except OSError as exc:
            errors.append(_error(directory, "cannot scan", exc))
        finally:
            if descriptor is not None:
                os.close(descriptor)

    return files, errors


def candidate_groups(files: Iterable[tuple[Path, int]]) -> list[list[Path]]:
    """Return only same-size groups, so unique-size files never get hashed."""
    by_size: dict[int, list[Path]] = defaultdict(list)
    for path, size in files:
        by_size[size].append(path)
    return [paths for paths in by_size.values() if len(paths) > 1]


def _same_file(left: os.stat_result, right: os.stat_result) -> bool:
    fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    return all(getattr(left, field) == getattr(right, field) for field in fields)


def hash_file(path: Path) -> tuple[str | None, str | None]:
    """Hash a stable, regular non-symlink file in bounded-size chunks."""
    descriptor: int | None = None
    try:
        before = path.stat(follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode):
            return None, f"cannot hash {display_path(path)}: no longer a regular file"

        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(path, flags)
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or not _same_file(before, opened):
            return None, f"cannot hash {display_path(path)}: file changed before reading"

        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            while chunk := handle.read(CHUNK_SIZE):
                digest.update(chunk)
        after = path.stat(follow_symlinks=False)
    except OSError as exc:
        return None, _error(path, "cannot read", exc)
    finally:
        if descriptor is not None:
            os.close(descriptor)

    if not _same_file(before, after):
        return None, f"cannot hash {display_path(path)}: file changed while reading"
    return digest.hexdigest(), None


def find_duplicates(root: Path) -> tuple[list[dict[str, object]], list[str]]:
    """Scan root and return sorted duplicate groups plus any scan errors."""
    files, errors = discover_files(root)
    by_digest: dict[str, list[Path]] = defaultdict(list)
    for paths in candidate_groups(files):
        for path in paths:
            digest, error = hash_file(path)
            if error:
                errors.append(error)
            elif digest is not None:
                by_digest[digest].append(path)

    duplicates = [
        {"sha256": digest, "paths": sorted(display_path(path) for path in paths)}
        for digest, paths in by_digest.items()
        if len(paths) > 1
    ]
    duplicates.sort(key=lambda group: (str(group["paths"][0]), str(group["sha256"])))
    return duplicates, errors


def render(duplicates: list[dict[str, object]], output_format: str) -> str:
    if output_format == "json":
        return json.dumps({"duplicates": duplicates}, sort_keys=True)
    return "\n\n".join(
        "\n".join([str(group["sha256"]), *(f"  {path}" for path in group["paths"])])
        for group in duplicates
    )


def validate_root(root: Path) -> str | None:
    try:
        info = root.stat(follow_symlinks=False)
    except OSError as exc:
        return _error(root, "cannot access", exc)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return f"invalid root {display_path(root)}: expected a directory (not a symlink)"
    return None


def main(argv: list[str] | None = None, stderr: TextIO | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="duplicate-file-report",
        description="Read-only SHA-256 duplicate-file finder.",
    )
    parser.add_argument("root", nargs="?", default=".", help="directory to scan (default: current directory)")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="report format (default: text)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    error_stream = stderr if stderr is not None else sys.stderr
    root = Path(args.root)

    validation_error = validate_root(root)
    if validation_error:
        print(f"error: {validation_error}", file=error_stream)
        return 2

    duplicates, errors = find_duplicates(root)
    report = render(duplicates, args.format)
    if report:
        print(report)
    for error in errors:
        print(f"error: {error}", file=error_stream)
    if errors:
        return 2
    return 1 if duplicates else 0


if __name__ == "__main__":
    raise SystemExit(main())
