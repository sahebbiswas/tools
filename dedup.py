#!/usr/bin/env python3
"""Find byte-for-byte duplicate files and optionally trim redundant copies.

The scan is recursive and content based: every regular file under the root is
hashed with SHA-256 (read in chunks) and grouped by digest across the whole
tree.  Nothing is deleted unless ``--trim`` is supplied; ``--all`` on its own
only widens the preview.

Recognised copy-number markers, immediately before the final extension:

- ``my_file (1).pdf`` (space, then a number in parentheses)
- ``my_file_1.pdf`` (underscore, then a number)

Default policy: a numbered copy is a removal candidate only when an identical
file with the unnumbered name sits in the same directory.  If a directory
holds only numbered variants of one name, the first (sorted) variant is kept
and the rest are candidates.

``--all`` policy: within each identical-content group, numbered variants and
``.bak`` files are candidates wherever they are, even without a matching
unnumbered name.  A non-numbered, non-``.bak`` file is preferred as the kept
copy; if every member is numbered or ``.bak``, one deterministic member is
kept.  At least one file per duplicate group is always retained.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Set, TextIO, Tuple

CHUNK_SIZE = 1024 * 1024
PARTIAL_HASH_SIZE = 64 * 1024
CACHE_FILENAME = ".dedup-cache.json"
CACHE_VERSION = 1
_COPY_MARKER = re.compile(r"^(?P<base>.+?)(?: \(\d+\)|_\d+)$")

GREEN = "\033[32m"
RED = "\033[31m"
RESET = "\033[0m"

_CONTROL_ESCAPES = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}

# Windows FILE_ATTRIBUTE_REPARSE_POINT: set on directory junctions and
# other reparse points, which Path.is_symlink() does not report.
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _display(text: object) -> str:
    """Escape control characters so untrusted names cannot spoof output."""
    out = []
    for char in str(text):
        code = ord(char)
        if char in _CONTROL_ESCAPES:
            out.append(_CONTROL_ESCAPES[char])
        elif code < 0x20 or 0x7f <= code <= 0x9f:
            out.append("\\x{:02x}".format(code))
        else:
            out.append(char)
    return "".join(out)


def _is_reparse_point(result: os.stat_result) -> bool:
    """True when a Windows lstat result carries the reparse-point flag."""
    attributes = getattr(result, "st_file_attributes", 0)
    return bool(attributes & _FILE_ATTRIBUTE_REPARSE_POINT)


def _is_directory_link(path: Path) -> bool:
    """True for a directory symlink or a Windows junction/reparse point.

    Junctions are not reported by Path.is_symlink(), so without the
    reparse-point check os.walk would descend into their target.
    """
    if path.is_symlink():
        return True
    try:
        return _is_reparse_point(os.lstat(path))
    except OSError:
        # Leave it to os.walk, whose error handler reports the problem.
        return False


def hash_file(path: Path) -> str:
    """Return the SHA-256 hex digest of *path*, reading in bounded chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _hash_prefix(path: Path) -> str:
    """Return the SHA-256 hex digest of the first PARTIAL_HASH_SIZE bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        digest.update(handle.read(PARTIAL_HASH_SIZE))
    return digest.hexdigest()


class _Progress:
    """Single-line live progress indicator written to a TTY stream."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._last_len = 0
        self._last_update = 0.0

    def update(self, scanned: int, duplicates: int, path: Path,
               force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_update < 0.05:
            return
        self._last_update = now
        width = shutil.get_terminal_size((80, 20)).columns
        max_len = max(width - 1, 20)
        prefix = "Scanning: {} file(s), {} dup(s) | ".format(
            scanned, duplicates)
        name = _display(path)
        available = max_len - len(prefix)
        if available <= 3:
            line = prefix[:max_len]
        elif len(name) > available:
            line = prefix + "..." + name[-(available - 3):]
        else:
            line = prefix + name
        pad = max(self._last_len - len(line), 0)
        self._stream.write("\r{}{}".format(line, " " * pad))
        self._stream.flush()
        self._last_len = len(line)

    def clear(self) -> None:
        if self._last_len:
            self._stream.write("\r{}\r".format(" " * self._last_len))
            self._stream.flush()
            self._last_len = 0


def _cache_matches(entry: Dict[str, object], info: os.stat_result) -> bool:
    """True when a cached entry matches the file's size and timestamps."""
    return (
        entry.get("size") == info.st_size
        and entry.get("mtime_ns") == info.st_mtime_ns
        and entry.get("ctime_ns") == info.st_ctime_ns
    )


def _load_cache(
    cache_path: Path,
) -> Tuple[Dict[str, Dict[str, object]], List[str]]:
    """Load the JSON scan cache from *cache_path*.

    Returns ``(entries, warnings)``.  A missing cache returns an empty dict
    with no warning; a corrupt, incompatible, or symlinked cache warns and
    falls back to an empty dict so scanning still proceeds.
    """
    if cache_path.is_symlink():
        return {}, [
            "warning: ignoring symlinked cache {}".format(
                _display(cache_path))
        ]
    try:
        raw = cache_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, []
    except OSError as error:
        return {}, [
            "warning: cannot read cache {}: {}".format(
                _display(cache_path), error.strerror or error)
        ]
    try:
        data = json.loads(raw)
    except ValueError as error:
        return {}, [
            "warning: ignoring invalid cache {}: {}".format(
                _display(cache_path), error)
        ]
    if (not isinstance(data, dict)
            or data.get("version") != CACHE_VERSION
            or not isinstance(data.get("files"), dict)):
        return {}, [
            "warning: ignoring incompatible cache {}".format(
                _display(cache_path))
        ]
    entries: Dict[str, Dict[str, object]] = {}
    for key, value in data["files"].items():
        if isinstance(key, str) and isinstance(value, dict):
            entries[key] = value
    return entries, []


def _save_cache(
    cache_path: Path,
    entries: Dict[str, Dict[str, object]],
) -> Optional[str]:
    """Atomically write *entries* to *cache_path*; return warning or None."""
    if cache_path.is_symlink():
        return "warning: refusing to overwrite symlinked cache {}".format(
            _display(cache_path))
    temp_path = cache_path.with_name(
        ".dedup-cache-{}.tmp".format(uuid.uuid4().hex))
    payload = {"version": CACHE_VERSION, "files": entries}
    try:
        with temp_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
        os.replace(temp_path, cache_path)
    except OSError as error:
        try:
            temp_path.unlink()
        except OSError:
            pass
        return "warning: cannot write cache {}: {}".format(
            _display(cache_path), error.strerror or error)
    return None


def scan(
    root: Path,
    progress: Optional[Callable[[int, int, Path], None]] = None,
    cache: Optional[Dict[str, Dict[str, object]]] = None,
    stats: Optional[Dict[str, int]] = None,
) -> Tuple[Dict[str, List[Path]], List[str]]:
    """Find byte-for-byte duplicate regular files under *root*.

    Groups files by size first so unique-sized files are never read or hashed.
    For same-size files larger than ``PARTIAL_HASH_SIZE``, a prefix digest is
    compared before reading the full file for SHA-256.  When *cache* is
    provided, saved hashes are reused for files whose size, modification time,
    and creation/change time are unchanged, and *cache* is updated in place
    with the current tree's entries.

    Returns ``(groups, warnings)`` where *groups* maps a digest to the sorted
    full paths sharing it.  Directory symlinks and Windows junctions are
    not followed and symlinked files are skipped, so the scan stays inside
    the requested tree.
    Unreadable files produce a warning and are left out of the mapping rather
    than being silently treated as unique.
    If *progress* is given, it is called with
    ``(files_processed, duplicate_files_found, current_path)`` as files are
    discovered and hashed.
    """
    by_size: Dict[int, List[Path]] = {}
    groups: Dict[str, List[Path]] = {}
    warnings: List[str] = []
    new_cache: Dict[str, Dict[str, object]] = {}
    path_keys: Dict[Path, str] = {}
    discovered = 0
    cache_path = root / CACHE_FILENAME

    def on_walk_error(error: OSError) -> None:
        warnings.append("warning: cannot scan {}: {}".format(
            _display(error.filename or root), error.strerror or error))

    for dirpath, dirnames, filenames in os.walk(root, onerror=on_walk_error):
        # Deterministic order; never descend into linked directories
        # (symlinks or Windows junctions/reparse points).
        dirnames[:] = sorted(
            name for name in dirnames
            if not _is_directory_link(Path(dirpath, name))
        )
        for name in sorted(filenames):
            path = Path(dirpath, name)
            if path == cache_path:
                continue
            try:
                info = os.lstat(path)
            except OSError as error:
                warnings.append("warning: cannot stat {}: {}".format(
                    _display(path), error.strerror or error))
                continue
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                continue
            discovered += 1
            by_size.setdefault(info.st_size, []).append(path)
            if cache is not None:
                rel_key = path.relative_to(root).as_posix()
                path_keys[path] = rel_key
                existing_entry = cache.get(rel_key)
                if (existing_entry is not None
                        and _cache_matches(existing_entry, info)):
                    new_cache[rel_key] = dict(existing_entry)
                else:
                    new_cache[rel_key] = {
                        "size": info.st_size,
                        "mtime_ns": info.st_mtime_ns,
                        "ctime_ns": info.st_ctime_ns,
                    }
            if progress is not None:
                progress(discovered, 0, path)

    hashed = 0
    duplicate_files = 0
    cache_hits = 0
    prefix_cache_hits = 0
    for size, paths in sorted(by_size.items()):
        if len(paths) < 2:
            continue
        if size > PARTIAL_HASH_SIZE:
            by_prefix: Dict[str, List[Path]] = {}
            for path in paths:
                if progress is not None:
                    progress(hashed, duplicate_files, path)
                entry = (new_cache.get(path_keys[path])
                         if cache is not None else None)
                cached_prefix = (entry.get("prefix_sha256")
                                 if entry is not None else None)
                if isinstance(cached_prefix, str):
                    prefix = cached_prefix
                    prefix_cache_hits += 1
                else:
                    try:
                        prefix = _hash_prefix(path)
                    except OSError as error:
                        warnings.append("warning: cannot read {}: {}".format(
                            _display(path), error.strerror or error))
                        continue
                    if entry is not None:
                        entry["prefix_sha256"] = prefix
                by_prefix.setdefault(prefix, []).append(path)
            candidate_groups = [
                bucket for bucket in by_prefix.values() if len(bucket) > 1
            ]
        else:
            candidate_groups = [paths]

        for bucket in candidate_groups:
            for path in bucket:
                hashed += 1
                if progress is not None:
                    progress(hashed, duplicate_files, path)
                entry = (new_cache.get(path_keys[path])
                         if cache is not None else None)
                cached_digest = (entry.get("sha256")
                                 if entry is not None else None)
                if isinstance(cached_digest, str):
                    digest = cached_digest
                    cache_hits += 1
                else:
                    try:
                        digest = hash_file(path)
                    except OSError as error:
                        warnings.append("warning: cannot read {}: {}".format(
                            _display(path), error.strerror or error))
                        continue
                    if entry is not None:
                        entry["sha256"] = digest
                group = groups.setdefault(digest, [])
                group.append(path)
                if len(group) == 2:
                    duplicate_files += 2
                elif len(group) > 2:
                    duplicate_files += 1

    if cache is not None:
        cache.clear()
        cache.update(new_cache)
    if stats is not None:
        stats["cache_hits"] = cache_hits
        stats["prefix_cache_hits"] = prefix_cache_hits

    for paths in groups.values():
        paths.sort(key=str)
    return groups, warnings


def unnumbered_name(path: Path) -> Optional[str]:
    """Return the filename with any copy-number marker removed, or None.

    ``my_file (1).pdf`` -> ``my_file.pdf``; ``my_file_2.pdf`` ->
    ``my_file.pdf``; ``my_file.pdf`` -> None (not a numbered copy).
    """
    match = _COPY_MARKER.match(path.stem)
    if match is None:
        return None
    return match.group("base") + path.suffix


def is_numbered(path: Path) -> bool:
    return unnumbered_name(path) is not None


def is_backup(path: Path) -> bool:
    return path.suffix.lower() == ".bak" and len(path.name) > len(".bak")


def _default_candidates(paths: Sequence[Path]) -> Set[Path]:
    """Same-directory, same-basename numbered copies only."""
    by_directory: Dict[Path, List[Path]] = {}
    for path in paths:
        by_directory.setdefault(path.parent, []).append(path)

    candidates: Set[Path] = set()
    for siblings in by_directory.values():
        names = {path.name for path in siblings}
        numbered_by_base: Dict[str, List[Path]] = {}
        for path in siblings:
            base = unnumbered_name(path)
            if base is None:
                continue
            if base in names:
                # The unnumbered original is present and identical; the
                # numbered copy is redundant.
                candidates.add(path)
            else:
                numbered_by_base.setdefault(base, []).append(path)
        for variants in numbered_by_base.values():
            if len(variants) > 1:
                # Only numbered variants of this name: keep the first in
                # sorted order, offer the rest.
                variants.sort(key=str)
                candidates.update(variants[1:])
    return candidates


def _all_candidates(paths: Sequence[Path]) -> Set[Path]:
    """Numbered and .bak members anywhere in the group."""
    eligible = [path for path in paths if is_numbered(path) or is_backup(path)]
    if len(eligible) == len(paths):
        # Every member looks disposable; retain one deterministic copy.
        return set(eligible[1:])
    return set(eligible)


def select_candidates(paths: Sequence[Path], expanded: bool) -> Set[Path]:
    """Choose removal candidates from one duplicate group.

    *paths* must be sorted.  The result never covers the whole group, so at
    least one copy is always retained.
    """
    if expanded:
        candidates = _all_candidates(paths)
    else:
        candidates = _default_candidates(paths)
    if len(candidates) >= len(paths):
        candidates.discard(paths[0])
    return candidates


def _colour(text: str, code: str, use_colour: bool) -> str:
    return "{}{}{}".format(code, text, RESET) if use_colour else text


def _render_tree(root: Path, paths: Sequence[Path], candidates: Set[Path],
                 trim: bool, use_colour: bool) -> List[str]:
    """Render one duplicate group as a directory tree of relative paths."""
    # Nested dict trie: name -> children; a leaf maps to its full path.
    tree: Dict[str, object] = {}
    for path in paths:
        node = tree
        parts = path.relative_to(root).parts
        for part in parts[:-1]:
            node = node.setdefault(part, {})  # type: ignore[assignment]
        node[parts[-1]] = path

    lines = [_display(root)]

    def walk(node: Dict[str, object], prefix: str) -> None:
        entries = sorted(node.items(), key=lambda item: item[0])
        for index, (name, child) in enumerate(entries):
            last = index == len(entries) - 1
            branch = "`-- " if last else "|-- "
            extension = "    " if last else "|   "
            if isinstance(child, dict):
                lines.append("{}{}{}/".format(prefix, branch, _display(name)))
                walk(child, prefix + extension)
            else:
                if child in candidates:
                    label = "remove" if trim else "would remove"
                    text = "{} [{}]".format(_display(name), label)
                    text = _colour(text, RED, use_colour)
                else:
                    text = _colour("{} [keep]".format(_display(name)), GREEN,
                                   use_colour)
                lines.append("{}{}{}".format(prefix, branch, text))

    walk(tree, "")
    return lines


def render_report(root: Path, groups: Dict[str, List[Path]], expanded: bool,
                  trim: bool, use_colour: bool) -> Tuple[str, int]:
    """Build the human-readable plan; also return the candidate count."""
    duplicates = {digest: paths for digest, paths in groups.items()
                  if len(paths) > 1}
    # Deterministic group order: by first path in each group.
    ordered = sorted(duplicates.items(), key=lambda item: str(item[1][0]))

    mode = "trim" if trim else "dry run"
    policy = "--all" if expanded else "default"
    lines = ["Mode: {} ({} policy)".format(mode, policy)]
    if not trim:
        lines.append("Nothing will be deleted; pass --trim to remove the "
                     "files marked [would remove].")
    lines.append("")

    total_candidates = 0
    total_files = 0
    for number, (digest, paths) in enumerate(ordered, start=1):
        candidates = select_candidates(paths, expanded)
        total_candidates += len(candidates)
        total_files += len(paths)
        lines.append("Duplicate group {} (sha256 {}, {} files)".format(
            number, digest[:12], len(paths)))
        lines.extend(_render_tree(root, paths, candidates, trim, use_colour))
        kept = len(paths) - len(candidates)
        if kept > 1:
            lines.append(
                "  note: {} identical file(s) are not eligible for removal "
                "under the {} policy and will be kept".format(kept - 1
                                                              if candidates
                                                              else kept,
                                                              policy))
        lines.append("")

    if not ordered:
        lines.append("No duplicate files found under {}.".format(
            _display(root)))
    else:
        lines.append(
            "{} duplicate group(s), {} file(s), {} {} for removal.".format(
                len(ordered), total_files, total_candidates,
                "selected" if trim else "that would be selected"))
    return "\n".join(lines), total_candidates


def _restore_quarantine(quarantine: Path, path: Path) -> bool:
    """Move a quarantined file back to *path* without overwriting anything.

    Returns True when the file is back at *path* and the quarantine name
    is gone, False when it is back but the quarantine name could not be
    removed (the caller warns about the extra copy).  Raises OSError when
    the file could not be restored and remains at the quarantine path.
    """
    if quarantine.is_symlink():
        # Link the symlink itself back; a rename could replace a file
        # recreated at the original path after any existence check.
        os.link(quarantine, path, follow_symlinks=False)
    else:
        try:
            # A hard link is the atomic no-overwrite restore: it fails
            # rather than replacing anything recreated at the original
            # path.
            os.link(quarantine, path)
        except OSError:
            # Filesystems without hard links (FAT/exFAT and similar)
            # reject os.link even when the original path is still free,
            # so fall back to a restore that still cannot overwrite a
            # recreated file.
            if os.name == "nt":
                # Windows rename already refuses to replace an existing
                # path.
                os.rename(quarantine, path)
                return True
            _restore_by_copy(quarantine, path)
    try:
        quarantine.unlink()
    except OSError:
        # Restored, but the quarantine name remains; caller warns.
        return False
    return True


def _restore_by_copy(quarantine: Path, path: Path) -> None:
    """Restore *quarantine* to *path* by copying, never overwriting.

    The original path is claimed exclusively first, so a recreated file
    makes the claim fail and is left untouched.  Content is copied into
    that claimed file rather than renamed over it: if another process
    swaps the placeholder for its own file mid-copy, the copy lands in
    the now-unlinked placeholder, the inode check below notices, and
    the quarantine copy is kept for the caller to report.
    """
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    placeholder = os.fstat(descriptor)
    try:
        source_stat = os.stat(quarantine)
        with quarantine.open("rb") as source, \
                os.fdopen(descriptor, "wb") as target:
            descriptor = -1  # owned by target now
            while True:
                chunk = source.read(CHUNK_SIZE)
                if not chunk:
                    break
                target.write(chunk)
            try:
                os.fchmod(target.fileno(), source_stat.st_mode)
                os.utime(target.fileno(),
                         ns=(source_stat.st_atime_ns,
                             source_stat.st_mtime_ns))
            except OSError:
                pass  # content restored; metadata is best-effort
        current = os.lstat(path)
        if (current.st_ino != placeholder.st_ino
                or current.st_dev != placeholder.st_dev):
            raise OSError("original path recreated during restore")
    except BaseException:
        if descriptor >= 0:
            os.close(descriptor)
        try:
            current = os.lstat(path)
            if (current.st_ino == placeholder.st_ino
                    and current.st_dev == placeholder.st_dev):
                os.unlink(path)  # remove only our own placeholder
        except OSError:
            pass
        raise


def trim_groups(
    groups: Dict[str, List[Path]],
    expanded: bool,
    removed_paths: Optional[Set[Path]] = None,
) -> Tuple[int, List[str]]:
    """Delete the selected candidates, revalidating content first.

    Returns ``(removed, warnings)``.  A group is skipped entirely when no
    retained copy still exists with the scanned content, and a candidate
    whose content changed since the scan is left alone.
    """
    removed = 0
    warnings: List[str] = []
    duplicates = {digest: paths for digest, paths in groups.items()
                  if len(paths) > 1}
    for digest, paths in sorted(duplicates.items(),
                                 key=lambda item: str(item[1][0])):
        candidates = select_candidates(paths, expanded)
        if not candidates:
            continue
        retained = [path for path in paths if path not in candidates]
        retained_ok = False
        for path in retained:
            try:
                if not path.is_symlink() and hash_file(path) == digest:
                    retained_ok = True
                    break
            except OSError:
                continue
        if not retained_ok:
            warnings.append(
                "warning: no retained copy of group {} still matches the "
                "scan; skipping its {} candidate(s)".format(
                    digest[:12], len(candidates)))
            continue
        for path in sorted(candidates, key=str):
            # Quarantine first: atomically rename the candidate aside, then
            # validate and delete the quarantined file.  A replacement
            # created at the original path during validation is a different
            # file and is never touched; a changed candidate is restored.
            quarantine = path.with_name(
                ".dedup-quarantine-{}".format(uuid.uuid4().hex))
            try:
                if path.is_symlink():
                    warnings.append(
                        "warning: {} changed since the scan; not "
                        "removed".format(_display(path)))
                    continue
                os.rename(path, quarantine)
            except OSError as error:
                warnings.append("warning: cannot remove {}: {}".format(
                    _display(path), error.strerror or error))
                continue
            try:
                valid = (not quarantine.is_symlink()
                         and quarantine.is_file()
                         and hash_file(quarantine) == digest)
            except OSError:
                valid = False
            if valid:
                try:
                    quarantine.unlink()
                    removed += 1
                    if removed_paths is not None:
                        removed_paths.add(path)
                except OSError as error:
                    # Deletion failed after the rename aside; put the
                    # candidate back rather than stranding it under the
                    # quarantine name, and name that path if the restore
                    # also fails (e.g. the original path was recreated).
                    try:
                        clean = _restore_quarantine(quarantine, path)
                    except OSError:
                        warnings.append(
                            "warning: cannot remove {}: {}; left at "
                            "{}".format(_display(path),
                                        error.strerror or error,
                                        _display(quarantine)))
                    else:
                        warnings.append(
                            "warning: cannot remove {}: {}; restored to "
                            "its original path".format(
                                _display(path), error.strerror or error))
                        if not clean:
                            warnings.append(
                                "warning: extra copy of {} left at "
                                "{}".format(_display(path),
                                            _display(quarantine)))
                continue
            # Changed since the scan: put it back without overwriting
            # anything created at the original path in the meantime.
            try:
                clean = _restore_quarantine(quarantine, path)
            except OSError:
                warnings.append(
                    "warning: {} changed since the scan and could not be "
                    "restored; left at {}".format(_display(path),
                                                  _display(quarantine)))
            else:
                warnings.append(
                    "warning: {} changed since the scan; not "
                    "removed".format(_display(path)))
                if not clean:
                    warnings.append(
                        "warning: extra copy of {} left at {}".format(
                            _display(path), _display(quarantine)))
    return removed, warnings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dedup.py",
        description=(
            "Recursively find byte-for-byte duplicate files under ROOT "
            "(SHA-256, grouped across the whole tree) and preview which "
            "redundant copies could be removed. Nothing is deleted unless "
            "--trim is given."),
        epilog=(
            "Recognised copy-number markers, immediately before the final "
            "extension: 'my_file (1).pdf' and 'my_file_1.pdf'. Default "
            "policy: only a numbered copy whose identical unnumbered "
            "original is in the same directory is a candidate (if only "
            "numbered variants of a name exist in a directory, the first "
            "is kept). --all additionally makes numbered variants and .bak "
            "files candidates anywhere in an identical-content group. At "
            "least one file per duplicate group is always kept, and each "
            "candidate is re-hashed immediately before removal. Directory "
            "symlinks and Windows junctions are not followed, and a "
            "symlinked or junction ROOT is rejected.\n\n"
            "Examples:\n"
            "  py .\\dedup.py .\\target              preview default policy\n"
            "  py .\\dedup.py .\\target --all        preview expanded policy\n"
            "  py .\\dedup.py .\\target --trim       "
            "remove default candidates\n"
            "  py .\\dedup.py .\\target --trim --all "
            "remove expanded candidates\n"
            "  py .\\dedup.py .\\target --rescan     "
            "ignore cache and rescan all files"),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", metavar="ROOT",
                        help="directory tree to scan recursively")
    parser.add_argument(
        "--all", action="store_true", dest="expanded",
        help="also select numbered-name and .bak duplicates across "
             "directories (preview only unless --trim is also given)")
    parser.add_argument(
        "--trim", action="store_true",
        help="actually delete the selected candidates "
             "(default: dry-run preview)")
    parser.add_argument(
        "--rescan", action="store_true",
        help="remove the cache file and force a full rescan")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).absolute()
    if _is_directory_link(root):
        print("error: {} is a symlink or junction; pass its target "
              "directory directly".format(_display(args.root)),
              file=sys.stderr)
        return 2
    if not root.is_dir():
        print("error: {} is not a directory".format(_display(args.root)),
              file=sys.stderr)
        return 2

    cache_path = root / CACHE_FILENAME
    cache_warnings: List[str] = []
    if args.rescan:
        cache: Dict[str, Dict[str, object]] = {}
        if cache_path.is_symlink():
            cache_warnings.append(
                "warning: refusing to remove symlinked cache {}".format(
                    _display(cache_path)))
        else:
            try:
                cache_path.unlink()
            except FileNotFoundError:
                pass
            except OSError as error:
                cache_warnings.append(
                    "warning: cannot remove cache {}: {}".format(
                        _display(cache_path), error.strerror or error))
    else:
        cache, cache_warnings = _load_cache(cache_path)

    stats: Dict[str, int] = {}
    progress = _Progress(sys.stderr) if sys.stderr.isatty() else None
    try:
        groups, warnings = scan(
            root,
            progress=progress.update if progress else None,
            cache=cache,
            stats=stats)
    finally:
        if progress is not None:
            progress.clear()
    warnings = cache_warnings + warnings
    save_warning = _save_cache(cache_path, cache)
    if save_warning is not None:
        warnings.append(save_warning)
    for warning in warnings:
        print(warning, file=sys.stderr)

    use_colour = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    report, _ = render_report(root, groups, args.expanded, args.trim,
                              use_colour)
    print(report)
    cache_hits = stats.get("cache_hits", 0)
    prefix_hits = stats.get("prefix_cache_hits", 0)
    if cache_hits or prefix_hits:
        parts = []
        if cache_hits:
            parts.append("{} full hash(es)".format(cache_hits))
        if prefix_hits:
            parts.append("{} prefix hash(es)".format(prefix_hits))
        print("Cache: reused {}.".format(", ".join(parts)))

    exit_code = 1 if warnings else 0
    if args.trim:
        removed_paths: Set[Path] = set()
        removed, trim_warnings = trim_groups(
            groups, args.expanded, removed_paths=removed_paths)
        if removed_paths:
            for path in removed_paths:
                cache.pop(path.relative_to(root).as_posix(), None)
            save_warning = _save_cache(cache_path, cache)
            if save_warning is not None:
                trim_warnings.append(save_warning)
        for warning in trim_warnings:
            print(warning, file=sys.stderr)
        print("Removed {} file(s).".format(removed))
        if trim_warnings:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
