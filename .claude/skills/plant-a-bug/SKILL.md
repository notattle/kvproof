---
name: plant-a-bug
description: Add a planted bug to NoTattle, to show that the proved build refuses a kind of mistake. Use for a new rule, or for our version of a bug that was reported in another engine.
---

# Plant a bug

1. Choose the rule that the bug breaks. If no rule covers it, do not add a rule for this one bug. Look for the general promise behind it, as in [the rules for promises](../../../docs/structure.md#promises). For a real bug, read its report and its fix first, and link the report. Write our own version, and never copy the code.
2. Make the smallest change in `CRATE/src/lib.rt` that a person could make by mistake. Build it. The build has to fail with exactly one error, in the expected function and for the expected clause.
3. If the bug only changes the shape of a proof, adapt the proof in the same patch, so that only the false claim is left. Never adapt it to hide the false claim.
4. Save the change with `git diff > bugs/NUMBER_what_goes_wrong.patch`, and undo it in your files.
5. Add a `plant` line to `verify.sh`: the patch, the function, the clause and the rule. If a proof by hand fails, also name its step.
6. Run the ordinary tests on the bug in a build with `proved = False`, on a copy. Do not add a test only to catch it. A bug that the tests miss is a useful result.
7. Add a row to `docs/planted-bugs.md`, and change the counts there and in the README.
