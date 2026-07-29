# duplicate-file-report

A small, dependency-free command that identifies duplicate regular files below a directory. It is strictly read-only: it never modifies, moves, or deletes a file.

## Install

Requires Python 3.11 or later.

```sh
python3 -m pip install .
duplicate-file-report ~/photos
```

It can also run directly from a checkout:

```sh
python3 duplicate_file_report.py ~/photos --format text
python3 duplicate_file_report.py ~/photos --format json
```

Use `duplicate-file-report --help` for the full command help, or `duplicate-file-report --version` for the installed version.

## Output

Text output prints a SHA-256 digest followed by its matching paths:

```text
<sha256>
  /photos/a.jpg
  /photos/archive/a-copy.jpg
```

JSON output is a deterministic object suitable for scripts:

```json
{"duplicates": [{"paths": ["/photos/a.jpg", "/photos/archive/a-copy.jpg"], "sha256": "<sha256>"}]}
```

Paths and duplicate groups are sorted deterministically. Filenames that cannot be represented as UTF-8 are rendered with backslash escapes, so they do not corrupt terminal or JSON output. When no duplicates exist, text output is empty and JSON output is `{"duplicates": []}`.

## Behavior and exit status

The scanner first groups files by byte size. It calculates SHA-256 only for sizes shared by at least two regular files, and reads candidate files in fixed-size chunks rather than loading them wholly into memory.

Symlinks are skipped, including symlinked directories. Every directory named exactly `.git` is skipped; directories merely containing `.git` in their name are still scanned. Directories and candidate files are opened without following a symlink where the platform supports it, and candidate-file identity is checked before and after hashing. If a root is invalid, a path is replaced, a file cannot be read, or a file changes while it is hashed, the command writes a concise error to standard error and returns `2` rather than silently producing an incomplete result.

| Exit code | Meaning |
| --- | --- |
| `0` | Scan completed and no duplicates were found. |
| `1` | Scan completed and duplicate files were found. |
| `2` | Invalid input or incomplete scan. |
