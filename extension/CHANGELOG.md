# Changelog

## 2.0.0

First release of the VS Code extension:

- Security and project-patterns agents, with selective context per file (AST + vector index).
- Review targets:
  - uncommitted work
  - this branch vs main
  - a GitHub pull request (in a separate worktree)
  - one file
  - the whole project
- Findings as editor diagnostics, in a sidebar list and in the Problems panel.
- Lightbulb actions, a chat panel for questions, and Submit to `ai_review/BUGS.md` and accepted choices.
- First-run setup: a private Python environment, and your OpenAI key in VS Code secret storage.
