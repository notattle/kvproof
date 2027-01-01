# Instructions for coding agents

NoTattle is a plugin for vLLM with a block manager in Rattle, and proofs that this manager keeps users' saved context apart. Read [README.md](README.md) first, then [docs/development.md](docs/development.md). `docs/proofs.md` has the exact claims.

## Commands

Everything runs in the container of the `Dockerfile`. The development guide has the `docker run` command that shares your files.

- Build the block manager and check its proofs: `bazel build //blocks`
- Run its tests: `bazel test --test_output=all //blocks:blocks_test`
- Verify everything: `docker build -t notattle . && docker run --rm --shm-size 2g notattle`

Never run another part of `verify.sh` on the working folder than `docs`. It edits files in place while it plants bugs.

## Rules

- Never make a contract, an invariant or a definition in `specs/` weaker to get a build. Ask first.
- Make a promise general. It says what must be true for users, for every input and every order of events, and never names one bug. Before you add one, try to extend or replace an old one. [The rules](docs/structure.md#promises) are short, so read them first.
- Never add axioms, `unsafe`, foreign code, `requires` clauses, `proved = False` or skipped proofs. A build with `proved = False` is no evidence for the code.
- Never change a test or a planted bug only to get the expected result.
- If you change code in a crate, make sure that its patches in `bugs/` still apply: `git apply --check -p1 bugs/NAME.patch`.
- Ask before you add a dependency. Do not commit models, wheels, keys or build output.
- Report failed and skipped steps with their output.

## Structure

[docs/structure.md](docs/structure.md) has all rules for folders, files and names. Read it before you add or move a file. The most important ones:

- Proved code and code that is only tested never share a crate. A program only does input and output, and a proved crate makes the decisions.
- Each crate is one folder at the top: `src/`, `specs/` for definitions, `proofs/` for proofs. Do not add folders such as `utils`, `common` or `scripts`.
- Contracts that others rely on are in `src/lib.rt`. All ordinary tests are in `src/tests.rt`.
- Split a file by topic, and not by length. Add a file before you add a crate.
- Use whole ordinary words. A test name is a true sentence, such as `another_user_gets_none_of_them`.
- Do not document what the code, a comment or a command already shows. Each other fact has one home in `docs/`, so link to it.
- Do not make files that nobody asked for, such as summaries, plans or notes.

## Documents and pull requests

- Fix each page that your change makes wrong, in the same change. The table in [the development guide](docs/development.md#keep-the-documents-up-to-date) says which page.
- Run `bash verify.sh docs` after each change to a document. It is safe on the working folder, and it is the only part that is.
- Before a pull request, run the tests that [the guide](docs/development.md#what-to-test-before-a-pull-request) lists for your change, and say in the pull request what you ran and what you did not.
- Do not write the comment `/verify` unless a maintainer asks for it. It starts several machines, unless only documents changed.

## Releases

[The guide](docs/development.md#make-a-release) has the steps, the settings and what to do if one fails. You can prepare the pull request of a release. Never push a tag that starts with `v`, approve the environment `pypi`, or change a setting on GitHub or PyPI, unless the maintainer said yes to exactly that. For a new version of vLLM, follow [its own guide](docs/development.md#support-a-new-vllm-version).

## Claims

- Say "proved" only for a contract that the build checks. `plug` and the vLLM adapter are only tested.
- Do not write that vLLM is proved, or that this is the first proof of a cache manager.
- A planted bug is our version of a mistake, and not the code of another project.
- If a claim changes, change `docs/proofs.md` in the same commit.

## Writing

Write plain English for a reader who is new to the field, and explain a term when you first use it. Keep the README short, and put details in `docs/`.
