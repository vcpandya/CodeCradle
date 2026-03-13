---
name: pr-generator
description: Create pull requests with rich context from CodeCradle
---

When invoked, create a PR with:
1. Summary of changes from git diff
2. Best practices that were applied (from Context Injector logs)
3. Review checklist based on confidence score
4. Impact radius summary (affected files/components)
5. Test coverage report for changed code
