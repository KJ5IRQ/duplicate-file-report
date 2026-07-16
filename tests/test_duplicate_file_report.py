import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import duplicate_file_report as report


class DuplicateFileReportTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def write(self, relative_path, content):
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def invoke(self, *arguments):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            status = report.main([str(self.root), *arguments], stderr=stderr)
        return status, stdout.getvalue(), stderr.getvalue()

    def test_distinct_files_have_no_report(self):
        self.write("one", b"first")
        self.write("two", b"second")
        status, stdout, stderr = self.invoke()
        self.assertEqual((status, stdout, stderr), (0, "", ""))

    def test_duplicate_and_empty_files(self):
        self.write("z/pair-b", b"same")
        self.write("a/pair-a", b"same")
        self.write("empty-a", b"")
        self.write("empty-b", b"")
        status, stdout, stderr = self.invoke()
        self.assertEqual(status, 1)
        self.assertEqual(stderr, "")
        empty_hash = hashlib.sha256(b"").hexdigest()
        same_hash = hashlib.sha256(b"same").hexdigest()
        self.assertEqual(
            stdout,
            f"{same_hash}\n  {self.root / 'a/pair-a'}\n  {self.root / 'z/pair-b'}\n\n"
            f"{empty_hash}\n  {self.root / 'empty-a'}\n  {self.root / 'empty-b'}\n",
        )

    @unittest.skipUnless(os.name == "posix", "byte filenames require POSIX")
    def test_non_utf8_filenames_are_rendered_without_surrogates(self):
        root_bytes = os.fsencode(self.root)
        for suffix in (b"bad-\xff-a", b"bad-\xff-b"):
            with open(root_bytes + b"/" + suffix, "wb") as handle:
                handle.write(b"same")
        status, stdout, stderr = self.invoke()
        self.assertEqual((status, stderr), (1, ""))
        self.assertIn("bad-\\xff-a", stdout)
        self.assertIn("bad-\\xff-b", stdout)
        self.assertNotIn("\udcff", stdout)

    def test_json_no_duplicates_is_an_empty_object(self):
        self.write("one", b"first")
        self.write("two", b"second")
        status, stdout, stderr = self.invoke("--format", "json")
        self.assertEqual((status, stderr), (0, ""))
        self.assertEqual(json.loads(stdout), {"duplicates": []})

    def test_multiple_groups_and_json_are_deterministic(self):
        self.write("b-2", b"bravo")
        self.write("b-1", b"bravo")
        self.write("a-2", b"alpha")
        self.write("a-1", b"alpha")
        first = self.invoke("--format", "json")
        second = self.invoke("--format", "json")
        self.assertEqual(first, second)
        status, stdout, stderr = first
        self.assertEqual((status, stderr), (1, ""))
        parsed = json.loads(stdout)
        self.assertEqual([group["paths"][0] for group in parsed["duplicates"]], [str(self.root / "a-1"), str(self.root / "b-1")])

    def test_nested_dot_git_is_excluded_but_similar_names_are_scanned(self):
        self.write("project/.git/one", b"hidden")
        self.write("project/.git/two", b"hidden")
        self.write("project/keep.git/one", b"visible")
        self.write("project/keep.git/two", b"visible")
        status, stdout, stderr = self.invoke()
        self.assertEqual((status, stderr), (1, ""))
        self.assertIn("keep.git", stdout)
        self.assertNotIn("/.git/", stdout)

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks unavailable")
    def test_symlinks_are_excluded(self):
        target = self.write("target", b"same")
        self.write("real-copy", b"same")
        os.symlink(target, self.root / "link")
        status, stdout, stderr = self.invoke()
        self.assertEqual((status, stderr), (1, ""))
        self.assertNotIn("link", stdout)

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "O_NOFOLLOW unavailable")
    def test_directory_replaced_by_symlink_is_not_traversed(self):
        directory = self.root / "to-replace"
        directory.mkdir()
        with tempfile.TemporaryDirectory() as outside_directory:
            outside = Path(outside_directory)
            (outside / "one").write_bytes(b"outside")
            (outside / "two").write_bytes(b"outside")
            original_open = report.os.open
            replaced = False

            def replace_then_open(path, flags):
                nonlocal replaced
                if not replaced and Path(path) == directory:
                    replaced = True
                    directory.rmdir()
                    os.symlink(outside, directory)
                return original_open(path, flags)

            with mock.patch.object(report.os, "open", side_effect=replace_then_open):
                files, errors = report.discover_files(self.root)
        self.assertTrue(replaced)
        self.assertEqual(files, [])
        self.assertTrue(any("cannot scan" in error and "to-replace" in error for error in errors))

    def test_invalid_and_missing_roots_return_two(self):
        file_path = self.write("file", b"x")
        for root in (self.root / "missing", file_path):
            stderr = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()):
                status = report.main([str(root)], stderr=stderr)
            self.assertEqual(status, 2)
            self.assertIn("error:", stderr.getvalue())

    def test_scan_failure_is_reported_and_returns_two(self):
        with mock.patch.object(report.os, "scandir", side_effect=PermissionError("denied")):
            status, stdout, stderr = self.invoke()
        self.assertEqual((status, stdout), (2, ""))
        self.assertIn("cannot scan", stderr)

    def test_stat_failure_is_reported_and_returns_two(self):
        entry = mock.Mock()
        entry.name = "unstatable"
        entry.stat.side_effect = PermissionError("denied")
        scanner = mock.MagicMock()
        scanner.__enter__.return_value = iter([entry])
        with mock.patch.object(report.os, "scandir", return_value=scanner):
            status, stdout, stderr = self.invoke()
        self.assertEqual((status, stdout), (2, ""))
        self.assertIn("cannot stat", stderr)
        self.assertIn("unstatable", stderr)

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "O_NOFOLLOW unavailable")
    def test_file_replaced_by_symlink_before_open_is_an_error(self):
        candidate = self.write("candidate", b"safe")
        target = self.write("target", b"other")
        original_open = report.os.open

        def replace_then_open(path, flags):
            if Path(path) == candidate:
                candidate.unlink()
                os.symlink(target, candidate)
            return original_open(path, flags)

        with mock.patch.object(report.os, "open", side_effect=replace_then_open):
            digest, error = report.hash_file(candidate)
        self.assertIsNone(digest)
        self.assertIn("cannot read", error)

    def test_file_changed_during_hash_is_an_error(self):
        path = self.write("changing", b"original payload")
        original_fdopen = report.os.fdopen
        changed = False

        class ChangingReader:
            def __init__(self, handle):
                self.handle = handle

            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                self.handle.close()
                return False

            def read(self, size=-1):
                nonlocal changed
                chunk = self.handle.read(size)
                if chunk and not changed:
                    changed = True
                    path.write_bytes(b"changed! payload")
                return chunk

        def changing_fdopen(descriptor, mode, *, closefd):
            return ChangingReader(original_fdopen(descriptor, mode, closefd=closefd))

        with mock.patch.object(report.os, "fdopen", side_effect=changing_fdopen), mock.patch.object(report, "CHUNK_SIZE", 1):
            digest, error = report.hash_file(path)
        self.assertTrue(changed)
        self.assertIsNone(digest)
        self.assertIn("file changed while reading", error)

    def test_hash_reads_in_fixed_size_chunks(self):
        path = self.write("large", b"0123456789")
        original_fdopen = report.os.fdopen
        read_sizes = []

        class LimitedReader:
            def __init__(self, handle):
                self.handle = handle

            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                self.handle.close()
                return False

            def read(self, size=-1):
                read_sizes.append(size)
                if size < 0 or size > 3:
                    raise AssertionError(f"unbounded read requested: {size}")
                return self.handle.read(size)

        def limited_fdopen(descriptor, mode, *, closefd):
            return LimitedReader(original_fdopen(descriptor, mode, closefd=closefd))

        with mock.patch.object(report.os, "fdopen", side_effect=limited_fdopen), mock.patch.object(report, "CHUNK_SIZE", 3):
            digest, error = report.hash_file(path)
        self.assertEqual(digest, hashlib.sha256(b"0123456789").hexdigest())
        self.assertIsNone(error)
        self.assertGreater(len(read_sizes), 1)
        self.assertTrue(all(size == 3 for size in read_sizes))

    def test_unique_sizes_are_not_hashed(self):
        self.write("one", b"1")
        self.write("two", b"22")
        with mock.patch.object(report, "hash_file", wraps=report.hash_file) as hasher:
            status, stdout, stderr = self.invoke()
        self.assertEqual((status, stdout, stderr), (0, "", ""))
        hasher.assert_not_called()

    def test_scan_errors_leave_json_output_parseable(self):
        self.write("one", b"same")
        self.write("two", b"same")
        with mock.patch.object(report, "hash_file", return_value=(None, "cannot read broken: denied")):
            status, stdout, stderr = self.invoke("--format", "json")
        self.assertEqual(status, 2)
        self.assertEqual(json.loads(stdout), {"duplicates": []})
        self.assertIn("cannot read broken", stderr)


if __name__ == "__main__":
    unittest.main()
