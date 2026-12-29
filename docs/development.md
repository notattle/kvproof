# Development guide

## Set up a new laptop

You need Git, Docker, 12 GB of memory for Docker, about 20 GB of free disk, and an x86-64 processor (Intel or AMD). The image has everything else: the compiler, Bazel, the models and vLLM. You do not need a cloud account or a key.

1. Install Git and Docker.
   - On a Mac with an Intel processor and [Homebrew](https://brew.sh): `brew install git colima docker`, and then `colima start --cpu 8 --memory 12 --disk 60`. After a restart of the Mac, run `colima start` again.
   - On Linux, install [Docker Engine](https://docs.docker.com/engine/install/).
2. Get the code and build the image. This downloads several gigabytes.

   ```sh
   git clone https://github.com/notattle/notattle
   cd notattle
   docker build -t notattle .
   ```

3. Make sure that it works. This plants four bugs in the engine, one at a time, and makes sure that the proved build refuses each one:

   ```sh
   docker run --rm notattle bash verify.sh bugs-engine
   ```

   The last line has to be `verify: the part bugs-engine gave the expected result`.

If you use Claude Code, start it in this folder. It reads `AGENTS.md` and the skills in `.claude/skills/`. You do not need it to work on the project.

### Computers that do not work yet

- Macs with an Apple processor (M1 or newer) are untested and need work. The compiler that we use is an x86-64 program, so it would have to run in emulation, or somebody would have to build it for ARM. If you try it, please open an issue with what happened. Until then, use an x86-64 Linux machine, or let GitHub Actions test your pull request.
- Windows is out of scope.

## Work on the code

Start a container that sees your files. The second volume keeps finished builds between containers.

```sh
docker run --rm -it -v "$PWD":/work/notattle -v notattle-build:/root/.cache notattle bash
```

In the container, build and test only the crate that you change:

```sh
bazel build //blocks
bazel test --test_output=all //blocks:blocks_test
```

| Crate | Build | Tests |
|---|---|---|
| Cache | `//cache:kvproof` | `//cache:kvproof_test` |
| Engine | `//engine` | `//engine:engine_test` |
| Server | `//server` | `//server:server_test` |
| Block manager | `//blocks` | `//blocks:blocks_test` |

`bazel build` checks every proof of the crate. If it exits with 0, each contract holds. Targets that end in `.dev` only check the proofs again, so build the program itself before you run it.

## Verify everything

Do not run `verify.sh` in a container that sees your files, because it edits them while it plants bugs. Use the copy in the image:

```sh
docker build -t notattle . && docker run --rm notattle
```

If every step gives the expected result, the exit status is 0. Otherwise it is not 0.

1. It makes sure that the compiler is the pinned one. The image also refuses a download whose SHA-256 checksum is wrong, such as a changed model file.
2. It searches our text for unsafe code, foreign code, axioms, unproved parts and `requires` clauses. An axiom is a statement that is assumed without a proof.
3. It builds everything from nothing, with every proof. This includes the proofs of Rattle's own library.
4. It makes sure that the build reported no axiom.
5. It runs the ordinary tests, with the 100,000 random sequences of messages.
6. It runs the demo of the cache, and then the engine with a small model. The second one stops with an error if a text or a count is not the expected one.
7. It compares the chat model with the reference, and runs a chat with and without the cache.
8. It starts the server and talks to it with `curl`: Ana and Ben chat, one answer is streamed, and each kind of refusal is shown.
9. It runs vLLM with its own block manager and with ours, and compares the two.
10. It adds an unfinished proof and then an axiom to a copy of our proofs, and makes sure that the build refuses each one.
11. It plants 28 bugs, one at a time.

To run one part, name it. The parts are `proofs`, `vllm`, `bugs-cache`, `bugs-engine`, `bugs-server` and `bugs-blocks`, for example:

```sh
docker run --rm notattle bash verify.sh bugs-engine
```

With a [Modal](https://modal.com) account, `modal run --env ENVIRONMENT modal_build.py` does the same on a machine with 12 cores and 32 GB of memory.

## What to test before a pull request

Test on your computer first. Choose the row that fits your change:

| You changed | Run |
|---|---|
| Only documents | `bash verify.sh docs`, which needs no container |
| One crate | Build and test that crate and each crate that uses it, then `verify.sh bugs-NAME` for it in the image |
| A contract, an invariant or a file in `specs/` | The same, and also `verify.sh proofs` in the image |
| `blocks`, `plug` or `vllm_plugin` | The same as for a crate, and also `verify.sh vllm` in the image |
| `verify.sh`, `Dockerfile` or `.bazelrc` | Everything |

Build the image again before you run a part in it, because it has a copy of your files.

## Pull requests

1. Make a branch, and keep one topic in it. For a large change, open an issue first.
2. Run the tests from the table above.
3. Open the pull request. Say what changed, why, what you ran and what you did not run. Say it clearly if a contract changed.
4. GitHub checks the documents on every push. It does not run the full verification by itself, because that needs six machines.
5. A maintainer reads the change and writes the comment `/verify`. The comment must have only this word. The result shows as the status `verify` on the commit.
6. After a new push, the status is gone, and a maintainer has to write `/verify` again. Merge only if the last commit has a green `verify`. A change that touches only documents does not need it.

Each push to `main` runs the full verification again, unless only documents changed. The workflows are in [`.github/workflows/`](../.github/workflows).

## Keep the documents up to date

A pull request that makes a page wrong has to fix that page. Do not leave it for later.

| You changed | Update |
|---|---|
| A contract, or what is only tested or trusted | [proofs.md](proofs.md). Update the README too if its short list changes. |
| How a part works | [design.md](design.md) |
| An option, a limit or an answer of the server | [server.md](server.md) |
| A planted bug, or a test that now catches one | [planted-bugs.md](planted-bugs.md), and each count of the bugs |
| The adapter, or a new measurement | [vllm.md](vllm.md), with the machine and the number of runs |
| A command, a tool, a version or a crate | This page and [structure.md](structure.md) |
| Something that is finished or planned | [roadmap.md](roadmap.md) |
| A rule for contributors | The page with the rule, and `AGENTS.md` if agents need it |

- Copy numbers and results from a real run, and never guess them. If something was not measured, write that.
- Run each command that you document.
- Remove text that is no longer true. Do not write "new" or "now", because that gets old.
- `verify.sh docs` finds broken links, wrong counts of the bugs, crates that no page names, pages that the README does not link, and a README that is too long. It cannot find a wrong claim, so the reviewer has to look for that.

## Rules for a change

- Follow [Structure and names](structure.md) for folders, files and names.
- Write the promise first, as an `ensures` clause. Then write the code, and then the proof.
- Do not make a contract, an invariant or a definition in `specs/` weaker to get a build. If a rule has to change, say so in the pull request.
- Do not add axioms, `unsafe`, foreign code, `requires` clauses or `proved = False`. `verify.sh` refuses them.
- A new rule needs a planted bug in `bugs/` that breaks it.
- Write in `docs/proofs.md` what is proved, what is only tested, and what the change trusts.

## Downloads

The image downloads these, each with a pinned checksum. None of them is in this repository.

| Download | License |
|---|---|
| Rattle, in an unofficial build from [rattle-school](https://github.com/rattle-school/rattle-toolchain), and Bazel | See each project |
| [`stories260K`](https://huggingface.co/karpathy/tinyllamas) by Andrej Karpathy | MIT |
| [`SmolLM2-135M-Instruct`](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct) by Hugging Face | Apache 2.0 |
| [vLLM](https://github.com/vllm-project/vllm), only for one test, with 151 Python packages in the versions of [`packages.txt`](../vllm_plugin/packages.txt) | Apache 2.0 for vLLM |

The code in `model/` follows the file format and the steps of [llama2.c](https://github.com/karpathy/llama2.c) by Andrej Karpathy.

## Files

| Path | Contents |
|---|---|
| `cache/src/lib.rt` | The cache, its contracts and its invariants |
| `cache/src/tests.rt` | The ordinary tests |
| `cache/specs/Lib.antt` | The definitions that the contracts use |
| `cache/proofs/Invariants.antt` | The loop invariants (facts that hold on each turn of a loop) |
| `cache/proofs/Lemmas.antt` | Small facts about lists, blocks and entries |
| `cache/proofs/Lib.antt` | The proofs that we wrote by hand. Rattle's tactic, which searches for proofs, finds the rest. |
| `demo/` | Ana, Ben and a public entry in the cache alone |
| `engine/` | The engine, with its contracts, definitions, proofs and tests |
| `model/` | The Llama model and its tokenizer |
| `story/` | The real model with and without the cache, then Ana and Ben. `sample.txt` is the text from the model's readme. |
| `server/` | The server's proved part, with its contracts, definitions, proofs and tests |
| `serve/` | The server program: the loop, which is only tested, and the run with `curl` |
| `blocks/` | The block manager, with its contracts, definitions, proofs and tests. `blocks/src/slow.rt` is the slow version of the rules for the tests. |
| `plug/` | The program that runs the block manager beside another program |
| `vllm_plugin/` | The adapter for vLLM 0.36.0, the two test programs, and the versions of the Python packages |
| `chat/` | A chat in the terminal, with no server |
| `compare/` | Compares the chat model with the reference |
| `reference/` | The reference answers, and the Python script that made them |
| `bugs/` | The planted bugs |
| `verify.sh` | All steps of the verification |
| `Dockerfile`, `modal_build.py` | The same image with all downloads, for Docker and for Modal |
| `AGENTS.md`, `.claude/skills/` | Instructions for coding agents |
