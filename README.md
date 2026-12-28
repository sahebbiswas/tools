# Developer tools

A small collection of standalone utilities for developer workflows, source-code analysis, and file management. Most tools are scripts intended to be run directly; see each guide for requirements and examples.

## Utilities

| Utility | Purpose | Documentation |
|---|---|---|
| `colors3.py` | ANSI true-colour helpers for Python console programs on Windows. | [Colors guide](docs/colors3.md) |
| `dedup.py` | Find byte-for-byte duplicate files recursively and optionally trim redundant numbered or `.bak` copies. | [Dedup guide](docs/dedup.md) |
| `exif_fix.py` | Create JPEG copies with updated capture-time and GPS metadata. | [EXIF guide](docs/exif_fix.md) |
| `preprocessor_conditions.py` | Analyze and simplify Boolean C/C++ preprocessor conditions. | [Preprocessor conditions guide](docs/preprocessor_conditions.md) |
| `file-github-issues` | Create GitHub issues in a batch from structured Markdown using PowerShell and GitHub CLI. | [GitHub issue batch guide](docs/file-github-issues.md) |

## Getting started

Choose the utility above and follow its guide for prerequisites, invocation, options, and examples. These scripts are independent; there is no repository-wide package installation step.

## Project

- [Contributing](CONTRIBUTING.md) — coding practices, testing, and contribution workflow.
- [License](LICENSE) — GNU GPL v3.0.
