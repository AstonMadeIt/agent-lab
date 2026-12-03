---
description: Verify receipts for a job or lab and report PROVEN/UNPROVEN per acceptance item.
agent: lab-auditor
subagent: true
---

Load independent-audit. For $ARGUMENTS: find the relevant receipts, run `python3 tools/receipt.py verify <file>` on each, rerun the tests named in the acceptance list, and return a table of item, verdict, evidence.
