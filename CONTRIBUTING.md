# Contributing

Thanks for helping improve this collection of utility scripts.

The goal of this repository is to provide practical tools that are easy to understand, run, and maintain. Contributions should preserve that character.

## Guiding principle: keep solutions simple

These are mostly standalone scripts, not a framework or a product platform. Prefer the smallest solution that completely and reliably solves the stated problem.

Before adding code:

1. Read the existing script, its README section, and related tests.
2. Identify the required behavior and important edge cases.
3. Check whether the standard library or an existing helper already solves the problem.
4. Make the smallest focused change that meets the requirement.

Avoid adding abstractions, configuration systems, dependencies, extension points, or generalized frameworks for hypothetical future needs. Do not introduce a class when a few clear functions are sufficient. Do not split a short script into many modules without a concrete reason. Avoid clever one-liners when ordinary code is easier to read.

A little duplication can be preferable to a shared abstraction that makes a simple script harder to follow. Refactor shared code when there is a real, repeated need and the abstraction makes the result simpler.

## Python practices

- **Compatibility:** Support Python 3.9 and newer. The CI workflow currently tests Python 3.9, 3.13, and 3.15.
- **Standard library first:** Prefer built-in modules. Add a runtime dependency only when it provides a clear benefit that would be unreasonable to implement simply with the standard library. Document installation and usage when a dependency is needed.
- **Readability:** Follow PEP 8 and the surrounding file's style. Use descriptive names, focused functions, straightforward control flow, and comments to explain non-obvious reasoning rather than restating code.
- **Types:** Add type annotations where they clarify function inputs, return values, or non-obvious data structures. Do not add elaborate typing machinery just to annotate every local variable.
- **Paths and files:** Use `pathlib.Path` or other standard path APIs instead of manually concatenating path strings. Use context managers for opened files. Handle large files incrementally rather than reading them all into memory when that matters.
- **Errors:** Report actionable errors. Catch specific exceptions where recovery is possible; avoid broad exception handling that hides defects or silently skips failures. Use a non-zero exit status when a command cannot complete successfully.
- **CLI behavior:** Use `argparse` for command-line options. Provide useful `--help` text and clear examples for non-obvious options. Keep normal output understandable, send diagnostics to standard error when appropriate, and use predictable exit codes.
- **Portability:** Prefer cross-platform Python and path handling unless a script is intentionally platform-specific. Do not assume the current working directory is the repository root.
- **Output:** Keep output deterministic where practical. Use terminal colors only when output is interactive, and preserve readable plain-text output when redirected.
- **Safety:** Treat destructive operations carefully. Never make deletion or overwriting an accidental default; provide a preview or require an explicit option when appropriate. Validate paths and inputs before modifying files.

Do not add a third-party formatter, linter, CLI framework, or other development tool solely to satisfy a preference. If a tool is introduced because it solves a real repository-wide need, document it and update CI deliberately.

## Tests

Tests are part of the change, not an optional follow-up.

- Put Python unit tests under `tests/`, using filenames such as `test_<script_name>.py`.
- For every code change, **attempt to add or update unit tests** that cover the changed behavior. If a test is genuinely impractical, explain why in the pull request.
- Add regression tests for reported bugs so the same issue is less likely to return.
- Cover normal behavior, important edge cases, invalid input, and error handling. For file utilities, use temporary directories and files rather than modifying real user data.
- Prefer pytest fixtures such as `tmp_path`, `monkeypatch`, and `capsys` to keep tests isolated. Test command-line behavior with a subprocess when that is the behavior users actually invoke.
- Use property-based testing (the repository currently uses Hypothesis) when it gives meaningful coverage of a broad input space. Do not force it onto simple deterministic behavior.
- Avoid tests that depend on network access, arbitrary sleeps, machine-specific paths, or fragile wall-clock timing.

Install the development test dependencies and run the suite from the repository root:

```powershell
py -m pip install pytest hypothesis
py -m pytest -q
```

On systems where the Python command is `python`, use:

```sh
python -m pip install pytest hypothesis
python -m pytest -q
```

The GitHub Actions workflow runs the test suite on Python 3.9, 3.13, and 3.15. Run the full suite before submitting a change, and investigate failures rather than assuming they are unrelated.

## Documentation

Update documentation as part of the implementation:

- **README.md:** Add or update the script's entry in the contents list and its usage section when adding a user-facing script, changing options, changing dependencies, or changing observable behavior. Include concise examples that a user can copy and run.
- **Script help:** Keep command-line help and error messages aligned with the actual behavior, especially for options that modify or delete files.
- **docs/:** Create a detailed page under `docs/` when a script needs substantial reference material, examples, design notes, or troubleshooting beyond what belongs in the README. Link that page from the relevant README section. Do not create extra documentation files or a `docs/` hierarchy for a small change that can be explained clearly in the README or script help.
- **Consistency:** Update examples and option descriptions whenever behavior changes. Do not leave documentation describing an old interface.

Keep the README useful as the entry point: a short introduction, a list of available tools, and enough usage information to get started. Put lengthy explanations in a linked document when they are genuinely useful.

## Pull requests

Keep each pull request focused on one feature, fix, or documentation change. Before opening it:

- Review the diff and remove unrelated edits (see [Scope and review](#scope-and-review) for what counts as unrelated), temporary files, generated output, and local configuration.
- Run the relevant tests; preferably run the full `python -m pytest -q` suite.
- Update the README and any detailed documentation affected by the change.
- Explain what changed, why it was needed, and how it was tested.
- Include test results and mention any behavior that remains intentionally unsupported or untested.
- Link the relevant issue when one exists.

A documentation-only change does not need artificial unit tests. A code change should normally include corresponding tests in `tests/`, as described above.

## Scope and review

A contribution does not need to solve every adjacent problem. Keep scope aligned with the requested behavior, preserve existing behavior unless a change is intentional, and explain any compatibility or usability impact. When in doubt, choose the clearest small implementation and document the trade-off.

That said, "unrelated" is narrow. A finding that shares the change's logic flow — the same script, helper, or validation path, including sibling shapes a review uncovers in its neighbourhood — should be fixed in the same pull request, with regression tests, rather than deferred. Defer only what is genuinely separate, such as a finding in a completely different source location whose fix would be reviewed on its own. When several deferred findings are siblings assumed to originate from the same logic flow, batch them into one issue with a section per finding instead of filing one issue per shape; check open issues first and add to an existing issue when it already covers the family.
