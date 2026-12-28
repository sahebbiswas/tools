import io
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).parents[1] / "dedup.py"
sys.path.insert(0, str(SCRIPT.parent))

import dedup  # noqa: E402


def write(root, relative, content=b"same content"):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def run(root, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(root), *args],
        capture_output=True, text=True)


def existing(root):
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name != dedup.CACHE_FILENAME)


# --- name recognition -------------------------------------------------------

@pytest.mark.parametrize("name,expected", [
    ("my_file (1).pdf", "my_file.pdf"),
    ("my_file (12).pdf", "my_file.pdf"),
    ("my_file_1.pdf", "my_file.pdf"),
    ("my_file_12.pdf", "my_file.pdf"),
    ("archive.tar (2).gz", "archive.tar.gz"),
    ("noext (3)", "noext"),
    ("my_file.pdf", None),
    ("my_file (draft).pdf", None),
    ("my_file_1a.pdf", None),
    ("2024_report.pdf", None),
])
def test_unnumbered_name(name, expected):
    assert dedup.unnumbered_name(Path(name)) == expected


@pytest.mark.parametrize("name,expected", [
    ("file.bak", True),
    ("file.pdf.bak", True),
    ("file.BAK", True),
    ("file.bak.pdf", False),
    (".bak", False),
])
def test_is_backup(name, expected):
    assert dedup.is_backup(Path(name)) is expected


# --- scanning ---------------------------------------------------------------

def test_scan_groups_cross_directory_duplicates(tmp_path):
    write(tmp_path, "a/one.txt")
    write(tmp_path, "b/deep/two.txt")
    write(tmp_path, "b/unique.txt", b"different")
    groups, warnings = dedup.scan(tmp_path)
    assert warnings == []
    duplicates = [paths for paths in groups.values() if len(paths) > 1]
    assert len(duplicates) == 1
    assert [path.name for path in duplicates[0]] == ["one.txt", "two.txt"]


def test_scan_does_not_follow_directory_symlinks(tmp_path):
    outside = tmp_path / "outside"
    write(outside, "secret.txt")
    root = tmp_path / "root"
    write(root, "kept.txt")
    write(root, "kept_copy.txt")
    try:
        os.symlink(outside, root / "link", target_is_directory=True)
        os.symlink(outside / "secret.txt", root / "file-link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    groups, warnings = dedup.scan(root)
    assert warnings == []
    scanned = [path for paths in groups.values() for path in paths]
    assert scanned == [root / "kept.txt", root / "kept_copy.txt"]


def test_unreadable_file_warns_and_scan_continues(tmp_path, monkeypatch):
    write(tmp_path, "good.txt")
    write(tmp_path, "bad.txt")
    real_hash = dedup.hash_file

    def flaky(path):
        if path.name == "bad.txt":
            raise PermissionError(13, "Permission denied")
        return real_hash(path)

    monkeypatch.setattr(dedup, "hash_file", flaky)
    groups, warnings = dedup.scan(tmp_path)
    assert len(warnings) == 1
    assert "bad.txt" in warnings[0]
    scanned = [path.name for paths in groups.values() for path in paths]
    assert scanned == ["good.txt"]


def test_scan_reports_progress_counts(tmp_path):
    write(tmp_path, "a.txt", b"dup")
    write(tmp_path, "b.txt", b"dup")
    write(tmp_path, "c.txt", b"unique")
    write(tmp_path, "d.txt", b"dup")
    events = []
    dedup.scan(
        tmp_path,
        progress=lambda s, d, p: events.append((s, d, p.name)))
    # Discovery pass visits all 4 files; hashing pass skips unique-sized c.txt.
    assert events == [
        (1, 0, "a.txt"),
        (2, 0, "b.txt"),
        (3, 0, "c.txt"),
        (4, 0, "d.txt"),
        (1, 0, "a.txt"),
        (2, 0, "b.txt"),
        (3, 2, "d.txt"),
    ]


def test_scan_skips_hashing_unique_sized_files(tmp_path, monkeypatch):
    write(tmp_path, "small.txt", b"1")
    write(tmp_path, "medium.txt", b"12345")
    write(tmp_path, "dup1.txt", b"same")
    write(tmp_path, "dup2.txt", b"same")
    hashed = []
    real_hash = dedup.hash_file

    def tracking_hash(path):
        hashed.append(path.name)
        return real_hash(path)

    monkeypatch.setattr(dedup, "hash_file", tracking_hash)
    groups, warnings = dedup.scan(tmp_path)
    assert warnings == []
    assert sorted(hashed) == ["dup1.txt", "dup2.txt"]
    assert len(groups) == 1


def test_scan_uses_prefix_hash_for_large_same_size_files(
        tmp_path, monkeypatch):
    size = dedup.PARTIAL_HASH_SIZE + 1024
    write(tmp_path, "diff_head_a.bin", b"A" * size)
    write(tmp_path, "diff_head_b.bin", b"B" * size)
    tail_a = b"C" * dedup.PARTIAL_HASH_SIZE + b"1" * 1024
    tail_b = b"C" * dedup.PARTIAL_HASH_SIZE + b"2" * 1024
    write(tmp_path, "same_head_a.bin", tail_a)
    write(tmp_path, "same_head_b.bin", tail_b)
    hashed = []
    real_hash = dedup.hash_file

    def tracking_hash(path):
        hashed.append(path.name)
        return real_hash(path)

    monkeypatch.setattr(dedup, "hash_file", tracking_hash)
    groups, warnings = dedup.scan(tmp_path)
    assert warnings == []
    # diff_head files are eliminated by prefix hash without a full read.
    assert sorted(hashed) == ["same_head_a.bin", "same_head_b.bin"]
    assert all(len(paths) == 1 for paths in groups.values())


# --- cache ------------------------------------------------------------------

def test_cache_reuses_saved_hash_when_unchanged(tmp_path, monkeypatch):
    write(tmp_path, "a.txt", b"same")
    write(tmp_path, "b.txt", b"same")
    cache = {}
    groups, warnings = dedup.scan(tmp_path, cache=cache)
    assert warnings == []
    assert len(groups) == 1
    assert "a.txt" in cache and "b.txt" in cache
    assert "sha256" in cache["a.txt"]

    def fail_hash(path):
        raise AssertionError("hash_file should not be called for cached file")

    monkeypatch.setattr(dedup, "hash_file", fail_hash)
    groups2, warnings2 = dedup.scan(tmp_path, cache=cache)
    assert warnings2 == []
    assert len(groups2) == 1


def test_cache_invalidates_when_file_changes(tmp_path, monkeypatch):
    file_a = write(tmp_path, "a.txt", b"same")
    write(tmp_path, "b.txt", b"same")
    cache = {}
    dedup.scan(tmp_path, cache=cache)

    # Change content and bump mtime so the cached entry must be invalidated.
    file_a.write_bytes(b"diff")
    info = file_a.stat()
    os.utime(file_a, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))

    hashed = []
    real_hash = dedup.hash_file

    def tracking_hash(path):
        hashed.append(path.name)
        return real_hash(path)

    monkeypatch.setattr(dedup, "hash_file", tracking_hash)
    groups, warnings = dedup.scan(tmp_path, cache=cache)
    assert warnings == []
    assert hashed == ["a.txt"]
    assert all(len(paths) == 1 for paths in groups.values())


def test_cache_reuses_prefix_hash_for_large_files(tmp_path, monkeypatch):
    size = dedup.PARTIAL_HASH_SIZE + 1024
    write(tmp_path, "a.bin", b"A" * size)
    write(tmp_path, "b.bin", b"B" * size)
    cache = {}
    dedup.scan(tmp_path, cache=cache)
    assert "prefix_sha256" in cache["a.bin"]
    assert "prefix_sha256" in cache["b.bin"]

    def fail_prefix(path):
        raise AssertionError("_hash_prefix should not be called on cache hit")

    monkeypatch.setattr(dedup, "_hash_prefix", fail_prefix)
    groups, warnings = dedup.scan(tmp_path, cache=cache)
    assert warnings == []
    assert groups == {}


def test_trim_removes_deleted_entries_from_cache(tmp_path):
    write(tmp_path, "my_file.pdf")
    write(tmp_path, "my_file (1).pdf")
    result = run(tmp_path, "--trim")
    assert result.returncode == 0
    cache_path = tmp_path / dedup.CACHE_FILENAME
    assert cache_path.is_file()
    data = json.loads(cache_path.read_text(encoding="utf-8"))
    assert data["version"] == dedup.CACHE_VERSION
    assert "my_file.pdf" in data["files"]
    assert "my_file (1).pdf" not in data["files"]


def test_invalid_cache_warns_and_rescans(tmp_path):
    write(tmp_path, "my_file.pdf")
    write(tmp_path, "my_file (1).pdf")
    (tmp_path / dedup.CACHE_FILENAME).write_text("{not json", encoding="utf-8")
    result = run(tmp_path)
    assert result.returncode == 1
    assert "ignoring invalid cache" in result.stderr
    assert "my_file (1).pdf [would remove]" in result.stdout


def test_cache_summary_reports_reused_hashes(tmp_path):
    write(tmp_path, "my_file.pdf")
    write(tmp_path, "my_file (1).pdf")
    first = run(tmp_path)
    assert first.returncode == 0
    assert "Cache: reused" not in first.stdout

    second = run(tmp_path)
    assert second.returncode == 0
    assert "Cache: reused 2 full hash(es)." in second.stdout


def test_rescan_removes_cache_and_rehashes(tmp_path):
    write(tmp_path, "my_file.pdf")
    write(tmp_path, "my_file (1).pdf")
    first = run(tmp_path)
    assert first.returncode == 0
    cache_path = tmp_path / dedup.CACHE_FILENAME
    assert cache_path.is_file()

    # Replace with a corrupt cache to prove --rescan removes it without
    # attempting to load it.
    cache_path.write_text("{stale", encoding="utf-8")
    rescanned = run(tmp_path, "--rescan")
    assert rescanned.returncode == 0
    assert rescanned.stderr == ""
    assert "Cache: reused" not in rescanned.stdout
    data = json.loads(cache_path.read_text(encoding="utf-8"))
    assert data["version"] == dedup.CACHE_VERSION
    assert "my_file.pdf" in data["files"]


def test_progress_line_updates_truncates_and_clears(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr(
        dedup.shutil, "get_terminal_size",
        lambda fallback: os.terminal_size((50, 20)))
    progress = dedup._Progress(stream)
    long_path = Path(
        "very/long/directory/structure/that/exceeds/width/file.txt")
    progress.update(1, 0, long_path, force=True)
    output = stream.getvalue()
    assert output.startswith("\rScanning: 1 file(s), 0 dup(s) | ...")
    assert len(output) - 1 <= 49
    progress.update(2, 1, Path("a\nb.txt"), force=True)
    assert "a\\nb.txt" in stream.getvalue()
    progress.clear()
    assert stream.getvalue().endswith("\r")


# --- default policy ---------------------------------------------------------

def test_default_preview_selects_only_same_directory_numbered_copy(tmp_path):
    write(tmp_path, "my_file.pdf")
    write(tmp_path, "my_file (1).pdf")
    write(tmp_path, "my_file_2.pdf")
    write(tmp_path, "elsewhere/my_file (3).pdf")   # different directory
    write(tmp_path, "other.pdf")                    # same dir, other name
    result = run(tmp_path)
    assert result.returncode == 0
    assert "my_file.pdf [keep]" in result.stdout
    assert "my_file (1).pdf [would remove]" in result.stdout
    assert "my_file_2.pdf [would remove]" in result.stdout
    assert "my_file (3).pdf [keep]" in result.stdout
    assert "other.pdf [keep]" in result.stdout
    assert "not eligible" in result.stdout
    # Dry run deletes nothing.
    assert len(existing(tmp_path)) == 5


def test_default_trim_removes_numbered_copies_keeps_original(tmp_path):
    write(tmp_path, "my_file.pdf")
    write(tmp_path, "my_file (1).pdf")
    write(tmp_path, "sub/my_file (1).pdf")
    result = run(tmp_path, "--trim")
    assert result.returncode == 0
    assert existing(tmp_path) == ["my_file.pdf", "sub/my_file (1).pdf"]


def test_default_different_extension_is_not_a_candidate(tmp_path):
    write(tmp_path, "my_file.pdf")
    write(tmp_path, "my_file (1).txt")
    result = run(tmp_path, "--trim")
    assert result.returncode == 0
    assert existing(tmp_path) == ["my_file (1).txt", "my_file.pdf"]


def test_default_only_numbered_variants_keep_one(tmp_path):
    write(tmp_path, "my_file (1).pdf")
    write(tmp_path, "my_file (2).pdf")
    write(tmp_path, "my_file_3.pdf")
    result = run(tmp_path, "--trim")
    assert result.returncode == 0
    assert existing(tmp_path) == ["my_file (1).pdf"]


def test_default_lone_numbered_copy_without_original_is_kept(tmp_path):
    write(tmp_path, "my_file (1).pdf")
    write(tmp_path, "unrelated.pdf")
    result = run(tmp_path, "--trim")
    assert result.returncode == 0
    assert existing(tmp_path) == ["my_file (1).pdf", "unrelated.pdf"]


def test_default_bak_file_is_not_a_candidate(tmp_path):
    write(tmp_path, "my_file.pdf")
    write(tmp_path, "my_file.pdf.bak")
    result = run(tmp_path, "--trim")
    assert result.returncode == 0
    assert existing(tmp_path) == ["my_file.pdf", "my_file.pdf.bak"]


# --- --all policy -----------------------------------------------------------

def test_all_alone_is_preview_only(tmp_path):
    write(tmp_path, "a/my_file.pdf")
    write(tmp_path, "b/my_file (1).pdf")
    write(tmp_path, "c/backup.bak")
    result = run(tmp_path, "--all")
    assert result.returncode == 0
    assert "my_file (1).pdf [would remove]" in result.stdout
    assert "backup.bak [would remove]" in result.stdout
    assert len(existing(tmp_path)) == 3


def test_all_trim_removes_numbered_and_bak_across_directories(tmp_path):
    write(tmp_path, "a/my_file.pdf")
    write(tmp_path, "b/my_file (1).pdf")
    write(tmp_path, "c/anything.bak")
    write(tmp_path, "d/plain.pdf")
    result = run(tmp_path, "--trim", "--all")
    assert result.returncode == 0
    assert existing(tmp_path) == ["a/my_file.pdf", "d/plain.pdf"]


def test_all_group_of_only_numbered_and_bak_keeps_one(tmp_path):
    write(tmp_path, "a/my_file (1).pdf")
    write(tmp_path, "b/my_file_2.pdf")
    write(tmp_path, "c/my_file.bak")
    result = run(tmp_path, "--trim", "--all")
    assert result.returncode == 0
    assert existing(tmp_path) == ["a/my_file (1).pdf"]


def test_all_never_removes_unnumbered_files(tmp_path):
    write(tmp_path, "a/one.txt")
    write(tmp_path, "b/two.txt")
    write(tmp_path, "c/three.txt")
    result = run(tmp_path, "--trim", "--all")
    assert result.returncode == 0
    assert len(existing(tmp_path)) == 3


# --- safety -----------------------------------------------------------------

def test_trim_revalidates_candidate_content(tmp_path, monkeypatch):
    original = write(tmp_path, "my_file.pdf")
    candidate = write(tmp_path, "my_file (1).pdf")
    groups, warnings = dedup.scan(tmp_path)
    assert warnings == []
    candidate.write_bytes(b"changed after scan")
    removed, trim_warnings = dedup.trim_groups(groups, expanded=False)
    assert removed == 0
    assert candidate.exists() and original.exists()
    assert any("changed since the scan" in w for w in trim_warnings)


def test_trim_skips_group_when_retained_copy_changed(tmp_path):
    original = write(tmp_path, "my_file.pdf")
    candidate = write(tmp_path, "my_file (1).pdf")
    groups, _ = dedup.scan(tmp_path)
    original.write_bytes(b"changed after scan")
    removed, trim_warnings = dedup.trim_groups(groups, expanded=False)
    assert removed == 0
    assert candidate.exists()
    assert any("no retained copy" in w for w in trim_warnings)


def test_select_candidates_never_covers_whole_group(tmp_path):
    paths = [write(tmp_path, name) for name in
             ("a (1).txt", "a (2).txt", "b.bak")]
    for expanded in (False, True):
        candidates = dedup.select_candidates(sorted(paths, key=str), expanded)
        assert len(candidates) < len(paths)


# --- CLI behaviour ----------------------------------------------------------

def test_no_duplicates(tmp_path):
    write(tmp_path, "one.txt", b"1")
    write(tmp_path, "sub/two.txt", b"2")
    result = run(tmp_path)
    assert result.returncode == 0
    assert "No duplicate files found" in result.stdout


def test_redirected_output_has_no_ansi_colours(tmp_path):
    write(tmp_path, "my_file.pdf")
    write(tmp_path, "my_file (1).pdf")
    result = run(tmp_path)
    assert "\033[" not in result.stdout


def test_missing_root_is_an_error(tmp_path):
    result = run(tmp_path / "does-not-exist")
    assert result.returncode == 2
    assert "not a directory" in result.stderr


def test_help_documents_patterns_and_rules():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"],
        capture_output=True, text=True)
    assert result.returncode == 0
    assert "my_file (1).pdf" in result.stdout
    assert "my_file_1.pdf" in result.stdout
    assert "--trim" in result.stdout
    assert ".bak" in result.stdout
    assert "junction" in result.stdout


# --- review regressions -----------------------------------------------------

def test_trim_replacement_created_during_validation_survives(
        tmp_path, monkeypatch):
    original = write(tmp_path, "my_file.pdf")
    candidate = write(tmp_path, "my_file (1).pdf")
    groups, _ = dedup.scan(tmp_path)
    real_hash = dedup.hash_file
    replaced = []

    def hash_then_replace(path):
        digest = real_hash(path)
        if path != original and not replaced:
            # Another process recreates the candidate path while the
            # candidate is being validated.
            replaced.append(True)
            candidate.write_bytes(b"replacement")
        return digest

    monkeypatch.setattr(dedup, "hash_file", hash_then_replace)
    removed, trim_warnings = dedup.trim_groups(groups, expanded=False)
    assert removed == 1
    assert trim_warnings == []
    assert candidate.read_bytes() == b"replacement"
    assert original.exists()


def test_trim_changed_candidate_restored_without_quarantine_left(tmp_path):
    write(tmp_path, "my_file.pdf")
    candidate = write(tmp_path, "my_file (1).pdf")
    groups, _ = dedup.scan(tmp_path)
    candidate.write_bytes(b"changed after scan")
    removed, _ = dedup.trim_groups(groups, expanded=False)
    assert removed == 0
    assert candidate.read_bytes() == b"changed after scan"
    assert not list(tmp_path.glob(".dedup-quarantine-*"))


def test_symlink_root_is_rejected(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    write(real, "my_file.pdf")
    candidate = write(real, "my_file (1).pdf")
    link = tmp_path / "link"
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    result = run(link, "--trim")
    assert result.returncode == 2
    assert "symlink" in result.stderr
    assert candidate.exists()


def test_display_escapes_control_characters():
    assert dedup._display("evil\x1b[31m.txt") == "evil\\x1b[31m.txt"
    assert dedup._display("line\nbreak.txt") == "line\\nbreak.txt"
    assert dedup._display("tab\there.txt") == "tab\\there.txt"
    assert dedup._display("cr\rhere.txt") == "cr\\rhere.txt"


@pytest.mark.skipif(
    os.name == "nt",
    reason="Windows forbids control characters in filenames")
def test_control_characters_in_filenames_are_escaped(tmp_path):
    write(tmp_path, "evil\x1b[31m.txt")
    write(tmp_path, "evil\x1b[31m (1).txt")
    write(tmp_path, "line\nbreak.txt")
    write(tmp_path, "line\nbreak (1).txt")
    result = run(tmp_path)
    assert result.returncode == 0
    assert "\x1b" not in result.stdout
    assert "\\x1b[31m" in result.stdout
    assert "line\\nbreak" in result.stdout


def test_trim_changed_candidate_restored_without_hard_links(
        tmp_path, monkeypatch):
    # Filesystems without hard links (FAT/exFAT) reject os.link; the
    # changed candidate must still come back to its original path.
    write(tmp_path, "my_file.pdf")
    candidate = write(tmp_path, "my_file (1).pdf")
    groups, _ = dedup.scan(tmp_path)
    candidate.write_bytes(b"changed after scan")
    if os.name != "nt":
        candidate.chmod(0o640)

    def no_hard_links(*args, **kwargs):
        raise PermissionError(1, "hard links unsupported")

    monkeypatch.setattr(os, "link", no_hard_links)
    removed, trim_warnings = dedup.trim_groups(groups, expanded=False)
    assert removed == 0
    assert candidate.read_bytes() == b"changed after scan"
    if os.name != "nt":
        assert candidate.stat().st_mode & 0o777 == 0o640
    assert not list(tmp_path.glob(".dedup-quarantine-*"))
    assert any("changed since the scan; not removed" in w
               for w in trim_warnings)


def test_trim_restore_without_hard_links_never_overwrites_recreated(
        tmp_path, monkeypatch):
    original = write(tmp_path, "my_file.pdf")
    candidate = write(tmp_path, "my_file (1).pdf")
    groups, _ = dedup.scan(tmp_path)
    candidate.write_bytes(b"changed after scan")
    real_hash = dedup.hash_file
    recreated = []

    def hash_then_recreate(path):
        digest = real_hash(path)
        if path != original and not recreated:
            recreated.append(True)
            candidate.write_bytes(b"recreated")
        return digest

    def no_hard_links(*args, **kwargs):
        raise PermissionError(1, "hard links unsupported")

    monkeypatch.setattr(dedup, "hash_file", hash_then_recreate)
    monkeypatch.setattr(os, "link", no_hard_links)
    removed, trim_warnings = dedup.trim_groups(groups, expanded=False)
    assert removed == 0
    # The recreated file is untouched; the changed candidate is reported
    # at its quarantine path rather than overwriting it.
    assert candidate.read_bytes() == b"recreated"
    quarantined = list(tmp_path.glob(".dedup-quarantine-*"))
    assert len(quarantined) == 1
    assert quarantined[0].read_bytes() == b"changed after scan"
    assert any("could not be restored" in w for w in trim_warnings)


def test_reparse_point_detection():
    # Windows junctions carry FILE_ATTRIBUTE_REPARSE_POINT (0x400) in the
    # lstat result even though is_symlink() is False for them.
    junction = SimpleNamespace(st_file_attributes=0x400 | 0x10)
    plain_dir = SimpleNamespace(st_file_attributes=0x10)
    posix = SimpleNamespace()
    assert dedup._is_reparse_point(junction) is True
    assert dedup._is_reparse_point(plain_dir) is False
    assert dedup._is_reparse_point(posix) is False


def test_scan_does_not_descend_into_directory_links(tmp_path, monkeypatch):
    write(tmp_path, "kept.txt")
    write(tmp_path, "kept_copy.txt")
    write(tmp_path, "junction/secret.txt")
    monkeypatch.setattr(
        dedup, "_is_directory_link",
        lambda path: path.name == "junction", raising=False)
    groups, warnings = dedup.scan(tmp_path)
    assert warnings == []
    scanned = [path for paths in groups.values() for path in paths]
    assert scanned == [tmp_path / "kept.txt", tmp_path / "kept_copy.txt"]


def test_junction_root_is_rejected(tmp_path, monkeypatch, capsys):
    write(tmp_path, "my_file.pdf")
    candidate = write(tmp_path, "my_file (1).pdf")
    monkeypatch.setattr(dedup, "_is_directory_link",
                        lambda path: True, raising=False)
    assert dedup.main([str(tmp_path), "--trim"]) == 2
    assert "junction" in capsys.readouterr().err
    assert candidate.exists()


def test_trim_quarantine_unlink_failure_restores_candidate(
        tmp_path, monkeypatch):
    write(tmp_path, "my_file.pdf")
    candidate = write(tmp_path, "my_file (1).pdf")
    groups, _ = dedup.scan(tmp_path)
    real_unlink = Path.unlink
    failures = []

    def fail_first_quarantine_unlink(self, *args, **kwargs):
        if self.name.startswith(".dedup-quarantine-") and not failures:
            failures.append(True)
            raise PermissionError(13, "permission denied")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_first_quarantine_unlink)
    removed, trim_warnings = dedup.trim_groups(groups, expanded=False)
    assert removed == 0
    # The candidate is back at its original path, not stranded under the
    # quarantine name.
    assert candidate.read_bytes() == b"same content"
    assert not list(tmp_path.glob(".dedup-quarantine-*"))
    assert any("cannot remove" in w and "restored" in w
               for w in trim_warnings)


def test_trim_quarantine_unlink_failure_reports_quarantine_path(
        tmp_path, monkeypatch):
    original = write(tmp_path, "my_file.pdf")
    candidate = write(tmp_path, "my_file (1).pdf")
    groups, _ = dedup.scan(tmp_path)
    real_hash = dedup.hash_file
    recreated = []

    def hash_then_recreate(path):
        digest = real_hash(path)
        if path != original and not recreated:
            recreated.append(True)
            candidate.write_bytes(b"recreated")
        return digest

    real_unlink = Path.unlink

    def fail_quarantine_unlink(self, *args, **kwargs):
        if self.name.startswith(".dedup-quarantine-"):
            raise PermissionError(13, "permission denied")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(dedup, "hash_file", hash_then_recreate)
    monkeypatch.setattr(Path, "unlink", fail_quarantine_unlink)
    removed, trim_warnings = dedup.trim_groups(groups, expanded=False)
    assert removed == 0
    # Restore cannot overwrite the recreated file, so the validated
    # candidate stays quarantined and the warning names that path.
    assert candidate.read_bytes() == b"recreated"
    quarantined = list(tmp_path.glob(".dedup-quarantine-*"))
    assert len(quarantined) == 1
    assert quarantined[0].read_bytes() == b"same content"
    assert any("left at" in w and quarantined[0].name in w
               for w in trim_warnings)


@pytest.mark.skipif(
    os.name == "nt",
    reason="Windows uses atomic os.rename instead of _restore_by_copy")
def test_trim_restore_placeholder_swap_never_overwrites(
        tmp_path, monkeypatch):
    write(tmp_path, "my_file.pdf")
    candidate = write(tmp_path, "my_file (1).pdf")
    groups, _ = dedup.scan(tmp_path)
    candidate.write_bytes(b"changed after scan")

    def no_hard_links(*args, **kwargs):
        raise PermissionError(1, "hard links unsupported")

    real_open = os.open

    def swap_placeholder(path, flags, mode=0o777, **kwargs):
        descriptor = real_open(path, flags, mode, **kwargs)
        # Another process removes the exclusive placeholder and
        # recreates the original path before restoration completes.
        os.unlink(path)
        Path(path).write_bytes(b"recreated")
        return descriptor

    monkeypatch.setattr(os, "link", no_hard_links)
    monkeypatch.setattr(os, "open", swap_placeholder)
    removed, trim_warnings = dedup.trim_groups(groups, expanded=False)
    assert removed == 0
    assert candidate.read_bytes() == b"recreated"
    quarantined = list(tmp_path.glob(".dedup-quarantine-*"))
    assert len(quarantined) == 1
    assert quarantined[0].read_bytes() == b"changed after scan"
    assert any("could not be restored" in w for w in trim_warnings)
