---
description: Start or resume the next lab from BUILD_ORDER.md (reads the vault first, checks the previous lab's gate).
agent: builder
---

Load the vault-ops and git-workflow skills.

1. Walk the retrieval ladder and find the newest handoff note.
2. Open BUILD_ORDER.md and identify the first lab whose acceptance is not yet PROVEN. $ARGUMENTS
3. Confirm the previous lab's acceptance has evidence (receipts, tests). If it does not, stop and report what is missing.
4. Restate the lab's goal, the rules it exercises, and its acceptance list in five lines or fewer.
5. Propose the first three small, testable steps and the branch name. Wait for the owner's go-ahead before any [WRITE] step that touches cloud state.
