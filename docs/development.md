# Development guide

## Set up

You need Docker with at least 12 GB of memory, about 20 GB of free disk, and an x86-64 processor. On a Mac with an Intel processor, `colima start --cpu 8 --memory 12 --disk 60` starts a Docker that is large enough. We did not try a Mac with an Apple processor.

```sh
git clone https://github.com/notattle/notattle && cd notattle
docker build -t notattle .
```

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

GitHub Actions runs all parts on each pull request and on each push to `main`, unless only documents changed. The workflow is in [`.github/workflows/verify.yml`](../.github/workflows/verify.yml).

With a [Modal](https://modal.com) account, `modal run --env ENVIRONMENT modal_build.py` does the same on a machine with 12 cores and 32 GB of memory.

## Rules for a change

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
