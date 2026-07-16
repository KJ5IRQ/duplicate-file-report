# Night plan: turn the duplicate-file MVP into a dependable CLI

The repository currently contains a 13-line proof of concept with no tests or usage contract. It reads every file fully into memory, hashes files that cannot possibly match, follows file symlinks, and lets filesystem errors escape as tracebacks. Keep the tool deliberately read-only, but make its results trustworthy and make it installable.

## [x] 1. Harden and optimize the scanner (completed)

**Files:** `duplicate_file_report.py`, `tests/test_duplicate_file_report.py`

- Refactor the one-line implementation into small typed functions for discovery, streaming SHA-256 hashing, duplicate grouping, rendering, and `main()`.
- Validate that `root` exists and is a directory. Report invalid roots and scan/read failures as concise messages on stderr rather than tracebacks or silently incomplete reports.
- Explicitly skip symlinks and every `.git` directory. Do not skip unrelated paths merely because their names contain the substring `.git`.
- Group regular files by byte size first and hash only size groups containing at least two files. Hash in fixed-size chunks so memory use is bounded for large files. Handle files that vanish or change while scanning as errors rather than emitting a potentially false match.
- Sort duplicate groups and paths deterministically. Preserve the useful exit-code contract: `0` means no duplicates, `1` means duplicates found, and `2` means invalid input or an incomplete scan.
- Add standard-library `unittest` coverage using temporary directories for: distinct files, duplicate and empty files, multiple duplicate groups, deterministic text and JSON output, nested `.git` exclusion, symlink exclusion, invalid/missing roots, a simulated read/stat failure, and the three exit statuses. Include a focused test proving unique-size files are not hashed.

**Verification:**

```sh
python3 -m unittest discover -s tests -v
python3 -m py_compile duplicate_file_report.py
```

## [x] 2. Package the command and document its contract (completed)

**Files:** `pyproject.toml`, `README.md`, `duplicate_file_report.py`

- Add minimal PEP 621 packaging with a `duplicate-file-report` console entry point; keep the project dependency-free and compatible with Python 3.10+.
- Write a concise README covering installation, direct-script and installed-command examples, text and JSON output examples, exit codes, SHA-256/size-prefilter behavior, symlink and `.git` handling, and the guarantee that the command never modifies or deletes files.
- Add `--version` and useful argparse help text without changing the positional-root / `--format {text,json}` interface from the MVP.

**Verification:**

```sh
python3 -m venv /tmp/duplicate-file-report-venv
/tmp/duplicate-file-report-venv/bin/pip install .
/tmp/duplicate-file-report-venv/bin/duplicate-file-report --version
/tmp/duplicate-file-report-venv/bin/duplicate-file-report --help
```

Then create a temporary fixture containing one duplicate pair, run both text and JSON modes through the installed command, and confirm they report the pair and exit `1`.

## [x] 3. Add automated quality gates (completed)

**Files:** `.github/workflows/test.yml`, `.gitignore`

- Add a GitHub Actions workflow that runs the unittest suite and build/install smoke test on Python 3.10, 3.11, 3.12, and 3.13.
- Ignore Python caches, virtual environments, coverage output, and package build artifacts so local verification does not dirty the repository.
- Run the same test and packaging checks locally before committing; inspect `git status` to ensure generated files are ignored and only intentional source files remain.

**Verification:**

```sh
python3 -m unittest discover -s tests -v
python3 -m pip wheel --no-deps --wheel-dir /tmp/duplicate-file-report-dist .
git status --short
```

## [x] 4. Protect the hash open against path-replacement races (completed)

- Open candidate files by descriptor with `O_NOFOLLOW` where available, compare file identity before opening and after hashing, and report a replacement as an incomplete scan.
- Cover replacement by a symlink between discovery and opening, then rerun tests and wheel build.

## [x] 5. Protect directory traversal against path-replacement races (completed)

- Open each directory by descriptor with `O_DIRECTORY | O_NOFOLLOW` where available before enumerating it, so a queued directory that becomes a symlink is reported rather than traversed.
- Cover a directory replaced by a symlink to an outside tree, then rerun tests and wheel build.

## [x] 6. Make the declared package license real (completed)

- Add the MIT license text referenced by package metadata and include it as the distribution license file.
- Rebuild the wheel and inspect its contents to verify the license ships with the package.

## [x] 7. Exercise installed report behavior in CI (completed)

- Extend the package smoke test to create a duplicate fixture and assert both installed text and JSON commands report it and return `1`.
- Re-run the same installed-command fixture check locally.

## [x] 8. Close output and failure-contract test gaps (completed)

- Assert the documented empty JSON object, ensure JSON remains parseable when a scan error returns `2`, and simulate a per-entry stat failure.
- Re-run the complete unittest suite and wheel build.

## [x] 9. Render non-UTF-8 filesystem paths safely (completed)

- Convert filesystem paths to a deterministic UTF-8/backslash-escaped display form before reporting them, including error paths.
- Cover byte filenames and verify the installed command emits safe bytes rather than a Unicode traceback.

## [x] 10. Restrict CI token permissions (completed)

- Explicitly limit the GitHub Actions token to repository read access; the workflow only checks out code and runs local tests.
- Re-run the local test and installed-command smoke checks after editing the workflow.

## [x] 11. Verify bounded hash reads (completed)

- Add a focused hash test whose file wrapper rejects unbounded reads and verifies the configured fixed chunk size is used through EOF.
- Re-run the unittest suite, compile check, and wheel build.

## [x] 12. Verify mutation detection during hashing (completed)

- Add a focused test that modifies an opened file after its first hash read and assert it is rejected as changed rather than emitted as a match.
- Re-run the unittest suite, compile check, and wheel build.
