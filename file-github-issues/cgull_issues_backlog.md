---
repo: sahebbiswas/cgull
---

## Specify the interprocedural fact and query contract
Labels: enhancement, security, priority-p1, i-1

Define the finite abstract domains and the rule-facing API before any summary-propagation code lands. This converts the existing interprocedural milestone design into an implementable semantic contract and prevents individual rules from inventing incompatible notions of safe, tainted, or unknown.

### Scope

- Specify lattice values and joins for provenance, format literalness, nullness, initialization, allocation/ownership, buffer extent, and certainty.
- Define stable symbolic locations for locals, parameters, globals, named struct members, and index-insensitive arrays.
- Define transfer behavior for assignments, aliases, actual/formal binding, returns, output parameters, and unknown calls.
- Define a small rule-neutral query API, including the evidence and certainty returned with each answer.
- Record conservative behavior for unsupported expressions, pointer arithmetic, casts, unions, variadic forwarding, callbacks, and function pointers.

### Acceptance criteria

- The design document contains a truth table or equivalent executable-level specification for every join operation.
- Every query has documented inputs, outputs, and `unknown` behavior.
- At least one worked example covers each of parameter flow, return flow, side effects, recursion, and an unresolved call.
- The contract explicitly states that `unknown` is never treated as safe.

### Independence and value

Documentation-only; can land without runtime changes. Gates the call-events and summary-propagation issues below.

## Add an interprocedural regression corpus and baseline metrics
Labels: enhancement, security, priority-p1

Create focused fixtures and a repeatable metrics report before changing rule behavior, independent of the contract doc above. Measures semantic improvements directly rather than relying only on Juliet function names or benchmark labels.

### Scope

- Add fixtures for direct wrappers, multiple callers, return propagation, output parameters, globals, aliases, header-defined helpers, recursion, and unresolved calls.
- Cover safe and unsafe source/sink combinations for format strings, command execution, memory copy bounds, and allocation lifecycle.
- Record current findings for relevant Juliet GoodSource/BadSink and BadSource/GoodSink variants.
- Add a script or test helper that reports expected true positives, expected negatives, false positives, and false negatives by rule and fixture family.

### Acceptance criteria

- The corpus contains at least 20 small cases and at least one safe/unsafe pair for every scenario listed above.
- A single documented command produces deterministic baseline counts.
- CI asserts the fixture expectations without requiring the future analyzer to pass cases currently marked as known gaps.
- Each known-gap expectation links back to the interprocedural milestone.

### Independence and value

Can land in parallel with the fact/query contract; has no production-code dependency. Makes future interprocedural progress measurable from day one.

## Emit explicit call events from CFG construction
Labels: enhancement, tech-debt, priority-p1, i-2

Represent calls as first-class CFG data instead of repeatedly rediscovering them from expression strings. The smallest production slice needed by call-graph construction and summary transfer.

### Scope

- Extend `CFGEvent` with direct callee identity, ordered actual argument expressions, optional result target, and source location.
- Emit call metadata for standalone calls, assignment/declaration initializers, return expressions, and nested value-producing calls supported by the parser.
- Preserve all existing reads, writes, allocation, and free event behavior.
- Mark indirect or unresolved callees explicitly rather than dropping them.

### Acceptance criteria

- Unit tests cover each supported call shape and assert argument order and result binding.
- Calls originating in expanded headers retain correct line-map provenance.
- Indirect calls produce an unresolved call event.
- The existing CFG and rule test suites pass unchanged.

### Dependencies

Uses the symbolic-location decisions from "Specify the interprocedural fact and query contract" (i-1) where available; land after that issue so event metadata matches the agreed abstract domains instead of needing rework.

## Add a regression fixture isolating the CGULL-023 uninitialized-memory false negatives
Labels: bug, security, priority-p1, i-1

The Juliet benchmark run (`benchmarks/run_juliet.py`) currently reports CGULL-023 at Precision 1.0 but Recall 0.11 — 8 of the analyzer's 9 total Juliet false negatives come from this single rule. It's currently only visible when results are broken down by rule ID; the CWE-457 rollup hides it because CGULL-021 (which covers the same CWE) catches everything. Land a fixture that pins down the miss cases before changing the rule.

### Scope

- Add a `tests/rules/CGULL-023/` corpus case set (this rule currently has no structured corpus coverage) covering the specific uninitialized-memory-use shapes the Juliet suite exercises and misses today.
- Record the current miss as an expected/known-gap assertion so the fix issue below has a concrete, verifiable target instead of a vague recall number.
- Note in the fixture which control-flow shapes (branch/loop/switch — CGULL's use-after-free rule is already documented as branch/loop/switch-sensitive; confirm whether CGULL-023 has the same sensitivity or is missing it) are involved.

### Acceptance criteria

- New fixtures reproduce the Juliet FN cases locally without requiring the full Juliet benchmark to run.
- Corpus coverage report (`tests/run_corpus.py`) now includes CGULL-023.

## Fix the CGULL-023 uninitialized-memory recall gap
Labels: bug, security, priority-p1, i-2

Close the detection gap pinned down by the regression fixture above.

### Scope

- Diagnose why CGULL-023 misses ~89% of the Juliet uninitialized-memory-use cases it should catch — likely candidates: missing control-flow sensitivity (branch/loop/switch) that CGULL-021/022 already have, or narrow AST-shape matching.
- Fix the rule logic; do not merely relax the fixture's expectations.
- Re-run `benchmarks/run_juliet.py` and confirm CGULL-023 recall improves without regressing precision or other rules' scores.

### Dependencies

Requires the CGULL-023 regression fixture (i-1) to land first so the fix has a concrete pass/fail target and the improvement is measurable.

## Add a dedicated CGULL-002 format-string precision fixture
Labels: bug, security, priority-p2

CGULL-002 shows Precision 0.5 in the Juliet benchmark (1 false positive out of only 2 evaluated cases). The sample size is too small to characterize the issue from the benchmark alone.

### Scope

- Add corpus cases isolating the specific FP pattern seen in the Juliet run (format-string call shape that CGULL-002 currently over-flags).
- Determine whether the FP is a genuine over-approximation worth tightening, or an acceptable conservative choice worth documenting as intentional.
- If tightened, verify no true positives are lost on the existing Juliet CWE-134 cases.

## Report Juliet benchmark results by rule ID by default
Labels: enhancement, tech-debt, priority-p2

`benchmarks/run_juliet.py --ci` output surfaces "Results by CWE" prominently; CWE-level rollups can hide a weak rule when a strong rule shares the same CWE (this is exactly what happened with CGULL-023 inside CWE-457). Rule-level output already exists but isn't the primary view.

### Scope

- Make the "Results by Rule" table the primary/first table in text, JSON, and markdown output modes, or at minimum feature it as prominently as the CWE table.
- Optionally add a `--min-f1-per-rule` CI flag so a single weak rule can fail CI even if the CWE aggregate looks fine.

### Acceptance criteria

- Existing `--min-f1` CI gate behavior is unchanged unless the new per-rule flag is explicitly passed.
- A rule scoring 0 recall inside a CWE where a sibling rule scores 1.0 recall is now visible without manually inspecting raw output.

## Expand Juliet CWE_RULE_MAP coverage beyond the current 9 CWEs
Labels: enhancement, security, priority-p2

`CWE_RULE_MAP` in `benchmarks/run_juliet.py` currently exercises only 9 CWEs / 41 test cases against a 46-rule catalog, so the CI F1 gate (`--min-f1 0.90`) only protects roughly a fifth of the shipped rule surface.

### Scope

- Identify additional rules with a corresponding Juliet CWE family (e.g. further CWE-190 arithmetic variants, CWE-590/CWE-415 free-related rules, CWE-561 dead-code-adjacent rules) and vendor the relevant Juliet subset the way the existing 9 are vendored.
- Extend `CWE_RULE_MAP` and the `CATEGORIES`-based control-flow variant coverage to the newly added CWEs.
- Confirm the CI `--min-f1` gate still passes, or file follow-up bug issues (in the style of the CGULL-023 fix above) for any rule that doesn't.

### Independence and value

Directly enlarges what the existing CI quality gate actually protects; no engine changes required.

## Backfill behavioral corpus tests for untested rules
Labels: tech-debt, security, priority-p2, i-1

18 of 46 shipped rules (CGULL-001, 005, 008–020, 024, 025, 044) have no `tests/rules/CGULL-*` structured corpus coverage — mostly the original launch-era rules, which are also the least recently touched and so the highest silent-regression risk. `tests/run_corpus.py` currently reports 60.87% rule behavioral coverage.

### Scope

- Add a `tests/rules/CGULL-NNN/` case set for each of the 18 untested rule IDs, following the existing corpus schema/conventions used by the other 28 rules.
- Prioritize CGULL-001 (Banned Functions) and CGULL-008–020 first, since they're the oldest and most foundational rules in the catalog.

### Acceptance criteria

- `tests/run_corpus.py` reports rule behavioral coverage materially above the current 60.87%, ideally covering all 46 rules.
- No existing corpus test regresses.

## Raise the corpus coverage CI gate as a ratchet
Labels: tech-debt, priority-p3, i-2

CI currently requires only `--min-coverage 40.0` in `tests/run_corpus.py`, well below the actual 60.87% achieved today — the gate isn't protecting anything right now, since coverage would have to regress by 20+ points to trip it.

### Scope

- Once the corpus backfill (i-1) lands, raise `--min-coverage` in `.github/workflows/ci.yml` to sit close to (not below) the newly achieved coverage percentage.
- Add a short comment in the CI workflow noting that this threshold is a ratchet and should be raised again whenever new rules gain corpus tests.

### Dependencies

Requires "Backfill behavioral corpus tests for untested rules" (i-1) to land first, or the new threshold has nothing to ratchet against.

## Implement `cgull scan --fix` to apply SAFE_FIX replacements
Labels: enhancement, priority-p2

`Issue.auto_fix_replacement` and `FixType.SAFE_FIX`/`SUGGESTED_FIX`/`MANUAL_REVIEW` are already populated by rules and rendered in JSON/text/markdown/SARIF output, but nothing in the CLI writes a fix back to disk. The data model already does the hard part; this only needs an apply path.

### Scope

- Add a `--fix` flag to `cgull scan` that applies only `SAFE_FIX` replacements directly to the scanned files (never `SUGGESTED_FIX` or `MANUAL_REVIEW`, which need human judgment).
- Default to a dry-run/diff-preview mode; require an explicit `--fix --write` (or similar two-flag pattern) to actually mutate files, to avoid silent data loss.
- Handle overlapping/conflicting fixes on the same line safely (skip and report rather than corrupt the file).
- Re-scan and report how many issues were auto-fixed vs. remain.

### Acceptance criteria

- Running `--fix --write` on a fixture with known SAFE_FIX findings produces byte-for-byte expected output.
- SUGGESTED_FIX and MANUAL_REVIEW findings are never modified.
- Unit tests cover: no-op on files with no SAFE_FIX findings, multiple fixes in one file, and a conflicting-fix skip case.

## Populate the SARIF `fixes` property from auto_fix_replacement
Labels: enhancement, priority-p3

SARIF 2.1.0 supports a `fixes` array per result so GitHub Code Scanning / GitLab SAST can show a one-click "apply suggested fix" in the PR UI, but `reporter.py`'s SARIF output currently doesn't populate it even though `auto_fix_replacement` is already available on every issue.

### Scope

- Map `SAFE_FIX` (and optionally `SUGGESTED_FIX`, clearly labeled as lower-confidence) findings' `auto_fix_replacement` into the SARIF `fixes` array with proper `artifactChanges`/`replacements` region data.
- Validate output against the vendored `tests/sarif-2.1.0.json` schema already in the test suite.

### Independence and value

Reuses data that already exists regardless of whether the `--fix` CLI flag above lands; sequencing after it is a nice-to-have for consistency (single source of truth for "is this finding safely fixable"), not a hard requirement.

## Add a composite GitHub Action wrapping `cgull scan`
Labels: enhancement, priority-p2

C-GULL already emits SARIF for native GitHub/GitLab security-tab integration, but there's no `action.yml`, so every consumer has to hand-write the pip-install-and-run steps themselves. For a security scanner, a one-line "add this action" is typically the primary adoption path.

### Scope

- Add a composite `action.yml` at the repo root (or `.github/actions/scan/`) that installs `cgull[ast]`, runs `cgull scan` with configurable inputs (target path, severity, fail-on, format), and optionally uploads SARIF via `github/codeql-action/upload-sarif`.
- Document usage in the README with a copy-pasteable workflow snippet.
- Add a small self-test workflow that runs the action against `examples/vulnerable_sample.c` and asserts it fails, and against `examples/clean_secure_code.c` and asserts it passes.

## Add a pre-commit-hooks config
Labels: enhancement, priority-p3

No `.pre-commit-hooks.yaml` exists, so C-GULL can't be dropped into a project's `pre-commit` pipeline the way most linters can. Low effort relative to the CLI already existing.

### Scope

- Add `.pre-commit-hooks.yaml` exposing a `cgull` hook (language: python, entry: `cgull scan`, appropriate `types`/`files` filter for `.c`/`.h`).
- Document the `repo: https://github.com/sahebbiswas/cgull` usage snippet in the README.

## Add CONTRIBUTING.md and issue templates
Labels: tech-debt, priority-p3

No `CONTRIBUTING.md` or `.github/ISSUE_TEMPLATE/` exists. Given the project already has a disciplined internal workflow (patch-file PRs synced to upstream tip, corpus/benchmark CI gates), documenting that expectation for outside contributors is low effort and reduces low-quality PR churn.

### Scope

- Add `CONTRIBUTING.md` covering: how to add a new rule (there's already a "Extending Ruleset" section in the README to link to), how corpus tests and the Juliet benchmark gate CI, and the expected PR/patch format.
- Add `.github/ISSUE_TEMPLATE/bug_report.md` and `feature_request.md` with fields for CGULL version, rule ID (if applicable), and a minimal reproducing C snippet.

## Add Dependabot config for dependencies and GitHub Actions
Labels: tech-debt, priority-p3

No `dependabot.yml` exists. The optional `pycparser`/`pcpp` dependencies and the pinned `actions/*`/`pypa/gh-action-pypi-publish` versions in the workflows currently require manual bumping.

### Scope

- Add `.github/dependabot.yml` with `package-ecosystem: pip` (root) and `package-ecosystem: github-actions` (`.github/workflows`), weekly schedule.

## Investigate and fix the PyPI publish gap
Labels: bug, priority-p2

The published PyPI package is at **0.9.8**, while `cgull/__init__.py` on `main` is at **0.9.13** — five versions of fixes, including recent CFG/allocation-summary work, are not reachable via `pip install cgull`. `publish-pypi.yml` triggers on `release: published`, so this is most likely a process gap (releases not being cut) rather than a broken workflow.

### Scope

- Confirm whether GitHub Releases have been created for versions 0.9.9–0.9.13; if not, cut them (trusted-publishing workflow should then run automatically).
- If releases were created but publishing failed, check the Actions run logs for `publish-pypi.yml` and fix the underlying failure.
- Consider adding a lightweight CI check that warns (not blocks) when `cgull.__version__` on `main` has drifted more than N versions ahead of the latest PyPI release, so this doesn't silently recur.
