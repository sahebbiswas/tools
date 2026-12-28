# dedup.py

Recursively find byte-for-byte duplicate files under a directory and,
optionally, remove redundant copies. The script is standard-library only and
supports Python 3.9 and newer.

Regular files are grouped by size first so unique-sized files are never read
or hashed. For same-size files larger than 64 KiB, a prefix SHA-256 digest is
compared before reading the full file in chunks, so identical content is
detected across different subdirectories as well as within one directory
without unnecessarily hashing non-matching files. Directory
symlinks and Windows junctions (reparse points) are not followed,
symlinked files are skipped, and a symlinked or junction ROOT is rejected
(pass its target directory directly). Control characters in filenames
are escaped in the report and progress output so they cannot spoof terminal
output. On an interactive terminal, a single-line progress indicator is
written to standard error while scanning (showing files scanned, duplicate
files found, and the current path) and cleared before warnings and the
report are printed; it is omitted when standard error is redirected.
Unreadable files are reported as warnings and excluded from the results;
the scan continues
with the rest of the tree.

Scan metadata and hashes are saved to `.dedup-cache.json` inside `ROOT` so
repeat scans can reuse saved hashes for files whose size, modification time,
and creation/change time are unchanged. If a file changes, its entry is
invalidated and re-hashed on the next scan; deleted files are pruned from the
cache, and files removed with `--trim` are dropped from the cache immediately.
The cache file itself is excluded from duplicate scanning, and `--trim` still
re-hashes retained copies and candidates immediately before deleting anything.
When cached hashes are reused, a summary line reports how many full and prefix
hashes were used from the cache. Pass `--rescan` to remove the cache file and
force a fresh full scan.

## Usage

```powershell
# Preview the default same-folder copy cleanup policy
py .\dedup.py .\target

# Preview the expanded policy (numbered files and .bak files)
py .\dedup.py .\target --all

# Execute the default cleanup policy
py .\dedup.py .\target --trim

# Execute the expanded cleanup policy
py .\dedup.py .\target --trim --all

# Ignore and remove the cache file to force a full rescan
py .\dedup.py .\target --rescan
```

Without `--trim` the script is a dry run and deletes nothing, including when
`--all` is supplied. The preview shows each duplicate group as a directory
tree: files that will be kept are marked `[keep]` (green on an interactive
terminal) and removal candidates `[would remove]` (red). Redirected output
contains no colour codes. Identical files that are not eligible for removal
under the selected policy are called out in a note under their group.

## Cleanup policies

Recognised copy-number markers, immediately before the final extension:

- `my_file (1).pdf` — space, then a number in parentheses
- `my_file_1.pdf` — underscore, then a number

**Default policy.** A numbered copy is a removal candidate only when an
identical file with the unnumbered name (`my_file.pdf`) is in the same
directory; the unnumbered original is kept. If a directory holds only
numbered variants of one name, the first in sorted order is kept and the
rest are candidates. A lone numbered file with no matching original, a
`.bak` file, and duplicates in other directories are reported but kept.

**`--all` policy.** Within each identical-content group, numbered variants
and `.bak` files are candidates wherever they are, even without a matching
unnumbered name. Selection is still content-hash based: a file is never
removed merely because its name looks like a copy or a backup. A
non-numbered, non-`.bak` file is preferred as the kept copy; if every
member of a group is numbered or `.bak`, one deterministic member is kept.

## Safety

- Deletion happens only with `--trim`; `--all` alone never deletes.
- At least one file per duplicate group is always retained, including
  groups made entirely of numbered or `.bak` names.
- Immediately before removal, each candidate is renamed aside to a
  quarantine name in the same directory and re-hashed there; only the
  validated quarantined file is deleted, so a replacement created at the
  original path during validation is never touched. A candidate whose
  content changed since the scan is restored (without overwriting anything
  recreated at its path, including on filesystems without hard links) and
  skipped with a warning; if deleting the quarantined file itself fails,
  the candidate is likewise restored, or left at its quarantine path with
  a warning naming that path when restoration is impossible. A group is skipped
  entirely if no retained copy still matches the scanned content.
- Filesystem errors are reported as warnings, processing continues where
  safe, and the exit status is non-zero when any warning occurred. A root
  that is not a directory exits with status 2.
