# preprocessor_conditions.py

Analyze conditional directives in C/C++-style source files without preprocessing or compiling the source itself. The script builds a nested tree from `#if`, `#elif`, `#else`, and `#endif`, including `#ifdef`, `#ifndef`, and C23 `#elifdef`/`#elifndef`.

It identifies branches that cannot be selected (`dead`), conditions that are always true under parent and preceding-branch constraints (`redundant`), simplifies Boolean expressions, and reports each branch's effective condition.

## Requirements

Python 3.9 or newer. The script has no runtime dependencies. Install the development test dependencies with:

```powershell
py -m pip install pytest hypothesis
```

## Basic usage

Analyze one file in text mode:

```powershell
py .\preprocessor_conditions.py .\source.c
```

Emit concise JSON, which omits unchanged branches:

```powershell
py .\preprocessor_conditions.py .\source.c --json
```

By default, reports show dead or redundant branches and conditions whose simplified or contextual form differs from the source. Add `--verbose` to include unchanged branches. For a complete JSON tree, use both flags:

```powershell
py .\preprocessor_conditions.py .\source.c --verbose
py .\preprocessor_conditions.py .\source.c --json --verbose
```

Pass multiple files for batch analysis, or recursively scan a directory for `.c`, `.cc`, `.cpp`, `.cxx`, `.h`, `.hh`, `.hpp`, and `.hxx` files:

```powershell
py .\preprocessor_conditions.py --recursive .\src\ --json
```

Batch JSON contains a `files` array with each path and its conditional tree; unless `--verbose` is supplied, unchanged branches are omitted. Batch text output labels reports with paths and, in concise mode, omits files with no displayed entries.

## Expression model and limitations

The expression parser supports Boolean flags, integer constants, `defined(X)` and `defined X`, `!`, `&&`, `||`, parentheses, comments, and backslash-continued directives. Value-bearing expressions using comparisons, arithmetic, bitwise operators, or function-like macros are retained as opaque Boolean predicates. The surrounding Boolean structure remains analyzable, and identical normalized predicates are recognized across branches. Text output labels them `opaque`; JSON output lists them in `opaque_predicates`.

Opaque predicates are not evaluated or related to different value expressions. For example, `VERSION >= 4` and `VERSION < 4` are independent facts, not assumed complements. Macro expansion is out of scope.

The ROBDD engine orders flags and opaque predicates by first appearance in the source. This deterministic-for-identical-input heuristic is not optimal for every Boolean function.

## Output and exit status

Interactive text output uses red for dead branches, yellow for redundant branches, green for changed conditions, gray for unchanged context, and cyan for opaque predicates and batch headings. Redirected text is plain; JSON is always uncolored.

- `--fail-on-findings`: return status 1 when a dead or redundant branch is found (useful in CI).
- Status 2: malformed directive structure, malformed expressions, or an unreadable/malformed input file. In batch mode, remaining files are still analyzed.

For example, in the following sequence, `#elif A` is dead because it requires both `!(A || B)` and `A`:

```c
#if A || B
#elif A
#endif
```

## Tests

Run the suite from the repository root:

```powershell
py -m pytest
```

The tests include Hypothesis-generated Boolean expressions and fixed regression cases for branch classification and simplification.
