# Instructions for coding agents

NoTattle is an LLM engine in Rattle, with proofs that users' saved context stays apart. Read [README.md](README.md) first, then [docs/development.md](docs/development.md). `docs/proofs.md` has the exact claims.

## Commands

Everything runs in the container of the `Dockerfile`. The development guide has the `docker run` command that shares your files.

- Build one crate and check its proofs: `bazel build //blocks`
- Run its tests: `bazel test --test_output=all //blocks:blocks_test`
- Verify everything: `docker build -t notattle . && docker run --rm notattle`

Never run `verify.sh` on the working folder. It edits files in place while it plants bugs.

## Rules

- Never make a contract, an invariant or a definition in `specs/` weaker to get a build. Ask first.
- Never add axioms, `unsafe`, foreign code, `requires` clauses, `proved = False` or skipped proofs. A build with `proved = False` is no evidence for the code.
- Never change a test or a planted bug only to get the expected result.
- If you change code in a crate, make sure that its patches in `bugs/` still apply: `git apply --check -p1 bugs/NAME.patch`.
- Ask before you add a dependency. Do not commit models, wheels, keys or build output.
- Report failed and skipped steps with their output.

## Claims

- Say "proved" only for a contract that the build checks. The model's math, the network loop, `plug` and the vLLM adapter are only tested.
- Do not write that vLLM is proved, or that this is the first proof of a cache manager.
- A planted bug is our version of a mistake, and not the code of another project.
- If a claim changes, change `docs/proofs.md` in the same commit.

## Writing

Write plain English for a reader who is new to the field, and explain a term when you first use it. Keep the README short, and put details in `docs/`.
