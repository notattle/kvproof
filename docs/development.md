# Development guide

## Set up a new laptop

You need Git, Docker, 12 GB of memory for Docker, about 20 GB of free disk, and an x86-64 processor (Intel or AMD). The image has everything else: the compiler, Bazel, the models and vLLM. You do not need a cloud account or a key.

1. Install Git and Docker.
   - On a Mac with an Intel processor and [Homebrew](https://brew.sh): `brew install git colima docker`, and then `colima start --cpu 8 --memory 12 --disk 60`. After a restart of the Mac, run `colima start` again.
   - On Linux, install [Docker Engine](https://docs.docker.com/engine/install/).
2. Get the code and build the image. This downloads several gigabytes. With the Docker of Homebrew, a warning says that the legacy builder is deprecated. The build works anyway.

   ```sh
   git clone https://github.com/notattle/notattle
   cd notattle
   docker build -t notattle .
   ```

3. Make sure that it works. This plants four bugs in the engine, one at a time, and makes sure that the proved build refuses each one:

   ```sh
   docker run --rm --shm-size 2g notattle bash verify.sh bugs-engine
   ```

   The last line has to be `verify: the part bugs-engine gave the expected result`.

If you use Claude Code, start it in this folder. It reads `AGENTS.md` and the skills in `.claude/skills/`. You do not need it to work on the project.

### Computers that do not work yet

- Macs with an Apple processor (M1 or newer) are untested and need work. The compiler that we use is an x86-64 program, so it would have to run in emulation, or somebody would have to build it for ARM. If you try it, please open an issue with what happened. Until then, use an x86-64 Linux machine, or let GitHub Actions test your pull request.
- Windows is out of scope.

## Work on the code

Start a container that sees your files. The second volume keeps finished builds between containers.

```sh
docker run --rm --shm-size 2g -it -v "$PWD":/work/notattle -v notattle-build:/root/.cache notattle bash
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
docker build -t notattle . && docker run --rm --shm-size 2g notattle
```

If every step gives the expected result, the exit status is 0. Otherwise it is not 0.

The titles of the steps in `verify.sh` say what it checks.

To run one part, name it. The parts are `proofs`, `models`, `vllm`, `web`, `bugs-cache`, `bugs-engine`, `bugs-server` and `bugs-blocks`. The start of the script also names a few small ones that are not in the full run. For example:

```sh
docker run --rm --shm-size 2g notattle bash verify.sh bugs-engine
```

With a [Modal](https://modal.com) account, `modal run --env ENVIRONMENT modal_build.py` does the same on a machine with 12 cores and 32 GB of memory.

## What to test before a pull request

Test on your computer first. Choose the row that fits your change:

| You changed | Run |
|---|---|
| Only documents | `bash verify.sh docs`, which needs no container |
| One crate | Build and test that crate and each crate that uses it, then `verify.sh bugs-NAME` for it in the image |
| A contract, an invariant or a file in `specs/` | The same, and also `verify.sh proofs` in the image |
| `blocks`, `plug` or `vllm_plugin` | The same as for a crate, and also `verify.sh vllm` and `verify.sh web` in the image. For a change that a GPU can notice, also [the notebook](#test-on-a-gpu) |
| The commands in `docs/vllm.md` | `bash verify.sh page` on a Linux machine without a GPU, after you made the package. GitHub also runs it. |
| `verify.sh`, `Dockerfile` or `.bazelrc` | Everything |

Build the image again before you run a part in it, because it has a copy of your files.

## Test on a GPU

GitHub's free machines have no GPU, so a person has to start this test. A notebook has the package and its GPU tests, and it runs on a free GPU of Kaggle or Google Colab. Commit first, because the report names the commit.

1. Make the package, as in the first step of [NoTattle for vLLM](vllm.md#set-it-up).
2. Make the notebook: `python3 vllm_plugin/notebook.py dist/notattle_vllm-*.whl tests notattle-gpu.ipynb`. Do not commit it. For the speed, make two more with `speed` and `speed-large` in the place of `tests`. A free session can be too short for all three together.
3. Import the file on Kaggle, turn on the GPU and the internet, and run everything.
4. Read `report.txt`. Its last line has to say `FAILED PARTS: 0`.

On your own machine with an NVIDIA GPU, `bash vllm_plugin/gpu.sh FOLDER` runs the same without a notebook. It writes the model to `/opt/smol`. vLLM 0.36.0 needs a driver for CUDA 13.

## Pull requests

1. Make a branch, and keep one topic in it. For a large change, open an issue first.
2. Run the tests from the table above.
3. Open the pull request. Say what changed, why, what you ran and what you did not run. Say it clearly if a contract changed.
4. GitHub checks the documents on every push. If you are no maintainer, one has to allow each of these runs. It does not run the full verification by itself, because that needs nine machines.
5. A maintainer reads the change and writes the comment `/verify`. The comment must have only this word. The result shows as the status `verify` on the commit.
6. After a new push, the status is gone, and a maintainer has to write `/verify` again. GitHub allows a merge into `main` only if the last commit has a green `docs` and a green `verify`, and nobody can push to `main` directly. If a pull request changes only documents, `/verify` skips the proofs and is done in seconds. The exception is `docs/vllm.md`, because the verification runs its commands.

Most of the time goes to the proofs of Rattle's own library, which only change with the compiler. So a run on `main` saves these results in GitHub's cache, and most jobs reuse them. The jobs `proofs` and `page` never do, and check everything from zero. A run for a pull request cannot save results, so it cannot put in a wrong one.

Each push to `main` runs the full verification again, unless only documents changed. The workflows are in [`.github/workflows/`](../.github/workflows).

## Keep the documents up to date

Do not write a document about something that the code, a comment or a command already shows, such as a list of functions, files or steps. Documents are for what the code cannot say: claims and their limits, reasons, measurements, plans, and how people work together. If a comment next to the code can say it, write the comment instead.

A pull request that makes a page wrong has to fix that page. Do not leave it for later.

| You changed | Update |
|---|---|
| A contract, or what is only tested or trusted | [proofs.md](proofs.md). Update the README too if its short list changes. |
| An option, a limit or an answer of the server | [server.md](server.md) |
| A planted bug, or a test that now catches one | [planted-bugs.md](planted-bugs.md), and each count of the bugs |
| The adapter, or a new measurement | [vllm.md](vllm.md), with the machine and the number of runs |
| A command, a tool or a version | This page |
| A crate | [structure.md](structure.md) |
| Something that is finished or planned | [roadmap.md](roadmap.md) |
| A rule for contributors | The page with the rule, and `AGENTS.md` if agents need it |

- Copy numbers and results from a real run, and never guess them. If something was not measured, write that.
- Run each command that you document.
- Remove text that is no longer true. Do not write "new" or "now", because that gets old.
- `verify.sh docs` finds broken links, wrong counts of the bugs, crates that [structure.md](structure.md) does not name, pages that the README does not link, and a README that is too long. It cannot find a wrong claim, so the reviewer has to look for that.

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
| [vLLM](https://github.com/vllm-project/vllm), only for the test of our package, with 151 Python packages in the versions of [`packages.txt`](../vllm_plugin/packages.txt) | Apache 2.0 for vLLM |

The code in `model/` follows the file format and the steps of [llama2.c](https://github.com/karpathy/llama2.c) by Andrej Karpathy.
