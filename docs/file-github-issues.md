# file-github-issues

`file-github-issues/file_github_issues.ps1` reads a schema-formatted Markdown file and creates one GitHub issue for each top-level `##` heading. It can add labels referenced in the Markdown and skips issue titles already present in the target repository.

See [ISSUE_MARKDOWN_SCHEMA.md](../file-github-issues/ISSUE_MARKDOWN_SCHEMA.md) for the complete input format and parsing rules.

## Prerequisites

1. Install the [GitHub CLI](https://cli.github.com/):

   ```powershell
   winget install --id GitHub.cli
   ```

2. Authenticate an account that can create issues in the target repository:

   ```powershell
   gh auth login
   ```

3. Permit local scripts to run if your PowerShell policy blocks them. A user-scoped setting is:

   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
   ```

   Confirm with `Y`, then reopen PowerShell. To apply a temporary policy only to the current PowerShell process instead:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   ```

   If a downloaded script is still blocked, unblock this file:

   ```powershell
   Unblock-File .\file-github-issues\file_github_issues.ps1
   ```

   Avoid an unrestricted machine-wide execution policy for this utility.

## Input example

```markdown
---
repo: owner/repository
---

## Correct pagination boundary
Labels: bug, priority-p2

The endpoint returns one item more than its requested page size.

## Add CSV export
Labels: enhancement

Export search results as CSV.
```

Each top-level `##` heading starts an issue. Use `###` or deeper headings within an issue body.

## Run

Validate the Markdown without creating issues:

```powershell
.\file-github-issues\file_github_issues.ps1 -MarkdownPath .\issues.md -DryRun
```

After reviewing the dry-run output, create the issues:

```powershell
.\file-github-issues\file_github_issues.ps1 -MarkdownPath .\issues.md
```

Override the `repo:` value in the Markdown when needed:

```powershell
.\file-github-issues\file_github_issues.ps1 -MarkdownPath .\issues.md -Repo other-owner/other-repo
```

## Runtime details

Requires PowerShell 5.1 or later. `-DelaySeconds` controls the delay between issue creations and defaults to one second. Review the dry-run output and target repository before running without `-DryRun`, because that invocation creates remote issues.
