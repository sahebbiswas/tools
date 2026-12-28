---
repo: sahebbiswas/cgull
---

## Reduce CGULL-002 false positives for safe format-string sources
Labels: bug, security, priority-p2

### Problem

The newly added Juliet CWE-134 `GoodSource/BadSink` variant produces a false
positive from `CGULL-002` (`Format String Vulnerabilities`). The source is a
fixed literal (`"fixed string"`), but the rule reports `printf(data)` solely
because the format argument is not syntactically a literal at the sink.

### Evidence

`python benchmarks/run_juliet.py --ci --min-f1 0.90` reports:

```text
CGULL-002  TP=1 FP=1 TN=1 FN=0  Precision=0.5000 Recall=1.0000 F1=0.6667
```

The false positive is in
`benchmarks/juliet/testcases/CWE134_Uncontrolled_Format_String__printf_01_baseline.c`,
function `CWE134_Uncontrolled_Format_String__printf_01_baseline_goodG2B`.

### Proposed fix

Add bounded intra-procedural format-string provenance. Treat a local buffer
initialized only from string literals as a safe format argument, while
continuing to report untrusted, externally supplied, or unknown provenance.

### Acceptance criteria

- The Juliet `goodG2B` oracle evaluates as TN for `CGULL-002`.
- The matching `bad` oracle remains TP.
- Add behavioral-corpus coverage for literal initialization, assignment, and
  unknown-provenance format arguments.

## Infer heap allocation capacity in CGULL-007 array-bounds analysis
Labels: enhancement, security, priority-p1

### Problem

`CGULL-007` detects the static-stack bounds case but does not retain the
capacity of a `malloc` allocation. Consequently it misses an immediately
out-of-bounds heap write.

### Evidence

The CI Juliet run reports:

```text
CGULL-007  TP=1 FP=0 TN=2 FN=1  Precision=1.0000 Recall=0.5000 F1=0.6667
CWE-122    TP=0 FP=0 TN=1 FN=1
```

The missed oracle is
`CWE122_Heap_Based_Buffer_Overflow__CWE129_01_baseline_bad`, which allocates
10 bytes and writes `data[10]`.

### Proposed fix

Track simple allocation-size expressions for `malloc`, `calloc`, `realloc`,
and aliases in the array-bounds data flow. Compare constant and guarded index
operations against the recovered capacity.

### Acceptance criteria

- The CWE-122 bad oracle is TP and its good counterpart is TN.
- Existing CGULL-007 stack and struct-member tests remain green.
- Add behavioral-corpus cases for `malloc(n)`, `calloc(count, size)`, aliases,
  and unknown allocation capacity.

## Propagate allocation nullness from caller to callee for CGULL-003
Labels: bug, security, priority-p2

### Problem

`CGULL-003` misses an unchecked allocation when `malloc` occurs in a caller
and the resulting pointer is dereferenced in an unguarded helper function.

### Evidence

`CWE690_NULL_Deref_From_Return__09_interprocedural_bad` allocates `ptr` in the
caller and passes it to `CWE690_09_bad_sink`, which dereferences it before a
NULL check. The focused benchmark records this oracle as FN. The matching good
sink checks `ptr != NULL`.

### Proposed fix

Extend function summaries with allocation-nullness facts for pointer arguments
and propagate them through direct calls. At the callee sink, report a pointer
whose caller-side allocation may be NULL unless every reachable path is
guarded.

### Acceptance criteria

- The CWE-690 interprocedural bad oracle becomes TP.
- The corresponding guarded good oracle remains TN.
- Add unit tests for one-hop calls, multiple call sites, and an unknown external
  callee without introducing cross-function false positives.

## Make Juliet expected rules specific to each oracle function
Labels: tech-debt, security, priority-p1

### Problem

The original manifest attaches multiple rule IDs to every oracle in some CWE
suites even where the source only exercises one rule. This was harmless when
the benchmark used any matching rule as a single CWE-level detection, but it
now distorts per-rule precision and recall.

### Evidence

The CWE-476 fixtures are direct NULL dereferences and list both `CGULL-003`
(unchecked allocation) and `CGULL-004` (missing NULL check). In the CI subset,
CGULL-004 detects all three bad oracles, while CGULL-003 is assigned four FNs
despite no allocation being present in those CWE-476 fixtures.

```text
CGULL-003  TP=2 FP=0 TN=6 FN=4  F1=0.5000
CGULL-004  TP=3 FP=0 TN=3 FN=0  F1=1.0000
```

The CWE-457 `CGULL-021`/`CGULL-023` pair should be audited in the same pass so
each rule is only evaluated against source patterns it is intended to detect.

### Proposed fix

Audit every `expected_rules` field in `benchmarks/juliet/manifest.json`. Keep
multiple IDs only if each is independently expected to report that specific
function; otherwise give the oracle its exact rule set or add a dedicated
fixture for the other rule.

### Acceptance criteria

- Every expected rule has a documented rationale and a corresponding source
  pattern in its oracle function.
- Per-rule metrics no longer count unrelated CWE-476 cases as CGULL-003 FNs.
- Add manifest-validation tests for expected-rule coverage and rule-specific
  oracle evaluations.
