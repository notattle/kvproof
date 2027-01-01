---
name: write-a-proof
description: Write or repair a Rattle proof in NoTattle. Use when bazel build reports goals that its tactic does not prove, or when a new contract needs a proof.
---

# Write a proof

Before you write a new contract, read [the rules for promises](../../../docs/structure.md#promises). If the contract would name one bug or one feature, make it more general first.

1. Read the error. It names the function, the goal and the known facts. Decide first whether the goal is true. If it is false, the code or the contract is wrong, and no proof will help.
2. If the goal is true, look for a missing loop invariant or a missing `ensures` clause on a function that is called. That is often simpler than a proof by hand.
3. Otherwise answer the goal in `CRATE/proofs/Lib.antt`, in the form that the error message prints: `pub NAME {𝓁} : NAME-goal {𝓁}`. Import `NAME-goal` from `Rattle.CRATE.crate.needs`.
4. Use the facts in `known`. `known.at-GOALNAME` has the facts of an earlier goal, so its answer can be used again.
5. If the tactic reaches its step limit, name the facts that it needs, as in `grind_qf only (facts)`, or split the goal with `let` steps.
6. Put facts about lists and blocks in `proofs/Lemmas.antt`, and loop invariants in `proofs/Invariants.antt`.
7. Build again after each goal: `bazel build //CRATE`.

In a crate with `#![total]`, a test needs `#[partial]`, and each of its functions needs `#[unconfined]`.

Do not use an axiom, a hole, `proved = False` or a `requires` clause, and do not make the contract weaker. If a goal survives five different approaches, stop and report the goal and what you tried.
