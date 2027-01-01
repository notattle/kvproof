# Development guide

## Set up a new laptop

You need Git, Docker, 12 GB of memory for Docker, about 20 GB of free disk, and an x86-64 processor (Intel or AMD). The image has everything else: the compiler, Bazel, a small model and vLLM. You do not need a cloud account or a key.

1. Install Git and Docker.
   - On a Mac with an Intel processor and [Homebrew](https://brew.sh): `brew install git colima docker`, and then `colima start --cpu 8 --memory 12 --disk 60`. After a restart of the Mac, run `colima start` again.
   - On Linux, install [Docker Engine](https://docs.docker.com/engine/install/).
2. Get the code and build the image. This downloads several gigabytes. With the Docker of Homebrew, a warning says that the legacy builder is deprecated. The build works anyway.

   ```sh
   git clone https://github.com/notattle/notattle
   cd notattle
   docker build -t notattle .
   ```

3. Make sure that it works. This plants the bugs in the block manager, one at a time, and makes sure that the proved build refuses each one:

   ```sh
   docker run --rm --shm-size 2g notattle bash verify.sh bugs
   ```

   The last line has to be `verify: the part bugs gave the expected result`.

If you use Claude Code, start it in this folder. It reads `AGENTS.md` and the skills in `.claude/skills/`. You do not need it to work on the project.

### Computers that do not work yet

- Macs with an Apple processor (M1 or newer) are untested and need work. The compiler that we use is an x86-64 program, so it would have to run in emulation, or somebody would have to build it for ARM. If you try it, please open an issue with what happened. Until then, use an x86-64 Linux machine, or let GitHub Actions test your pull request.
- Windows is out of scope.

## Work on the code

Start a container that sees your files. The second volume keeps finished builds between containers.

```sh
docker run --rm --shm-size 2g -it -v "$PWD":/work/notattle -v notattle-build:/root/.cache notattle bash
```

In the container, build and test the block manager:

```sh
bazel build //blocks
bazel test --test_output=all //blocks:blocks_test
```

`bazel build` checks every proof of the crate. If it exits with 0, each contract holds. Targets that end in `.dev` only check the proofs again, so build the program itself before you run it.

## Verify everything

Do not run `verify.sh` in a container that sees your files, because it edits them while it plants bugs. Use the copy in the image:

```sh
docker build -t notattle . && docker run --rm --shm-size 2g notattle
```

If every step gives the expected result, the exit status is 0. Otherwise it is not 0.

The titles of the steps in `verify.sh` say what it checks.

To run one part, name it. The parts are `proofs`, `vllm`, `web`, `pair`, `demo` and `bugs`. The start of the script also names a few small ones that are not in the full run. For example:

```sh
docker run --rm --shm-size 2g notattle bash verify.sh proofs
```

## What to test before a pull request

Test on your computer first. Choose the row that fits your change:

| You changed | Run |
|---|---|
| Only documents | `bash verify.sh docs`, which needs no container |
| `blocks` or `plug` | Build and test the crate, then `verify.sh bugs`, `verify.sh vllm`, `verify.sh web`, `verify.sh pair` and `verify.sh demo` in the image |
| `vllm_plugin` | `verify.sh vllm`, `verify.sh web`, `verify.sh pair` and `verify.sh demo` in the image. For a change that a GPU can notice, also [the notebook](#test-on-a-gpu) |
| A contract, an invariant or a file in `specs/` | The same as for `blocks`, and also `verify.sh proofs` in the image |
| The commands in `docs/vllm.md` | `bash verify.sh page` on a Linux machine without a GPU, after you made the package. GitHub also runs it. |
| `verify.sh`, `Dockerfile` or `.bazelrc` | Everything |

Build the image again before you run a part in it, because it has a copy of your files.

## Test on a GPU

GitHub's free machines have no GPU, so a person has to start this test. A notebook has the package and its GPU tests, and it runs on a free GPU of Kaggle or Google Colab. Commit first, because the report names the commit.

1. Make the package, as in [Check the file](vllm.md#check-the-file), but from your commit.
2. Make the notebook: `python3 vllm_plugin/notebook.py dist/notattle_vllm-*.whl tests notattle-gpu.ipynb`. Do not commit it. For the speed, make two more with `speed` and `speed-large` in the place of `tests`. A free session can be too short for all three together. With `pair`, the notebook tests two vLLM processes on two GPUs, and compares their speed too. On Kaggle, choose GPU T4 x2 for it. With `timing`, it measures [what the time of an answer tells](results.md#what-the-time-of-an-answer-tells).
3. Import the file on Kaggle, turn on the GPU and the internet, and run everything.
4. Read `report.txt`. Its last line has to say `FAILED PARTS: 0`.

On your own machine with an NVIDIA GPU, `bash vllm_plugin/gpu.sh FOLDER` runs the same without a notebook. It writes the model to `/opt/smol`. vLLM 0.36.0 needs a driver for CUDA 13.

## Pull requests

1. Make a branch, and keep one topic in it. For a large change, open an issue first.
2. Run the tests from the table above.
3. Open the pull request. Say what changed, why, what you ran and what you did not run. Say it clearly if a contract changed.
4. GitHub checks the documents on every push. If you are no maintainer, one has to allow each of these runs. It does not run the full verification by itself, because that needs several machines.
5. A maintainer reads the change and writes the comment `/verify`. The comment must have only this word. The result shows as the status `verify` on the commit.
6. After a new push, the status is gone, and a maintainer has to write `/verify` again. If a job fails while vLLM starts, read its last step. If it says `invalid opcode`, the machine's processor misses an instruction that vLLM's package for a CPU uses, so run the failed jobs again. GitHub allows a merge into `main` only if the last commit has a green `docs` and a green `verify`, and nobody can push to `main` directly. If a pull request changes only documents, `/verify` skips the proofs and is done in seconds. The exception is `docs/vllm.md`, because the verification runs its commands.
7. An admin approves the change, and then somebody with write access can merge it. An admin can merge without an approval. Before the merge, the branch needs the newest `main`, so a maintainer has to write `/verify` again after such an update. Each new commit removes the approval.

Most of the time goes to the proofs of Rattle's own library, which only change with the compiler. So a run on `main` saves these results in GitHub's cache, and most jobs reuse them. The jobs `proofs` and `page` never do, and check everything from zero. A run for a pull request cannot save results, so it cannot put in a wrong one.

Each push to `main` runs the full verification again, unless only documents changed. The workflows are in [`.github/workflows/`](../.github/workflows).

## Support a new vLLM version

vLLM has no fixed interface for a block manager, so any version can change what our adapter needs. That is why each version of the package works with exactly one version of vLLM, and refuses all others. If we change to another vLLM, the second number of our version goes up, as from 0.1.0 to 0.2.0. A repair for the same vLLM raises the third one.

GitHub looks for a new vLLM once a week with [`new-vllm.yml`](../.github/workflows/new-vllm.yml), and tries it. To try any version yourself, you need Docker:

```sh
bash verify.sh try 0.35.0
```

For 0.35.0, the version before ours, 15 of the 31 parts that we need are different. The adapter stops there with an error, because that version cannot let a request wait for another one. So expect real work with each version.

1. Read what it says about the parts of vLLM. [`parts.py`](../vllm_plugin/parts.py) lists everything that the adapter uses or replaces, and what we assume about it. The run names each part that changed.
2. Read the new code of each changed part, and decide whether the assumption is still true. A green test does not replace this, because the tests cannot see every order of events. Look also for a new setting that changes who may use a block or when, because the adapter has to refuse it.
3. Repair the adapter. If a rule of the manager has to change, open an issue first.
4. Set the new version in `VLLM` in `vllm_plugin/src/notattle_vllm/__init__.py`, the three lines in the `Dockerfile`, `verify.sh` (the checksums of the files of vLLM and triton), `packages.txt` (from `pip freeze` in the image of the trial, without the lines with ` @ `), and the documents that name it. `verify.sh docs` finds some that you forgot.
5. Write the new fingerprints in that image with `python3 vllm_plugin/parts.py write`.
6. Run everything, also [the notebooks](#test-on-a-gpu), and then [make a release](#make-a-release).

## Make a release

A release puts a new version of [`notattle-vllm`](https://pypi.org/project/notattle-vllm/) on PyPI. Only a maintainer can do this, because it needs a tag and an approval on GitHub. Nobody builds or uploads a file by hand. A version on PyPI can never be replaced, also after a delete, so practice first if the workflow changed.

```text
pull request ──> merge ──> tag v0.1.0 ──> verify ──> TestPyPI ──> install on a clean machine ──> approval ──> PyPI
```

1. In a pull request, set `__version__` in `vllm_plugin/src/notattle_vllm/__init__.py`, the version in the commands of [Check the file](vllm.md#check-the-file), and the entry in [the changes](../CHANGELOG.md).
2. After the merge, push a tag with the same version: `git tag v0.1.0 && git push origin v0.1.0`.
3. [`release.yml`](../.github/workflows/release.yml) verifies the commit, uploads the tested package to TestPyPI (PyPI's copy for practice), and installs it from there on a clean machine.
4. Then it waits. Make sure that the checksum on TestPyPI is the one in the log of the run, and allow the last step on the page of the run. This uploads the same file to PyPI.
5. Install it from PyPI once, with the commands of [the setup page](vllm.md#set-it-up).

To practice, set a version such as `0.1.0rc1` in a commit that only the tag has: `git switch --detach`, commit, and push the tag `v0.1.0rc1`. The workflow then stops after the third step. The next try needs `rc2`, because TestPyPI does not take a version twice either.

If something fails:

| What you see | What to do |
|---|---|
| A test fails, and the last step of the job says `invalid opcode` | The processor of that machine misses an instruction that vLLM needs. Run the failed jobs again. |
| Another test fails | Nothing was uploaded. Repair it in a pull request, delete the tag, and push it again after the merge. |
| The upload to TestPyPI worked, and a later step failed | Raise the version, because this one is used up on TestPyPI. |
| The version on PyPI has a mistake | Yank it on PyPI, so that `pip` no longer chooses it, and release a new one. For a security problem, also publish an advisory on GitHub. |

These settings make it work, and a person has to change them on the websites:

| Where | Setting |
|---|---|
| PyPI and TestPyPI, "Publishing" | A trusted publisher for the repository `notattle/notattle`, the workflow `release.yml` and the environment `pypi` or `testpypi`. So there is no key to store. |
| GitHub, "Environments" | `pypi` needs the approval of a maintainer, and `testpypi` does not |
| GitHub, "Actions" | Only actions from GitHub are allowed, and `pypa/gh-action-pypi-publish` at the commit that `release.yml` names. If you update it, change both. |

## Keep the documents up to date

Do not write a document about something that the code, a comment or a command already shows, such as a list of functions, files or steps. Documents are for what the code cannot say: claims and their limits, reasons, measurements, plans, and how people work together. If a comment next to the code can say it, write the comment instead.

A pull request that makes a page wrong has to fix that page. Do not leave it for later.

| You changed | Update |
|---|---|
| A contract, or what is only tested or trusted | [proofs.md](proofs.md). The README's table "What is proved" has only main promises, which cover every sequence of events. All others stay on the claims page. |
| A planted bug, or a test that now catches one | [planted-bugs.md](planted-bugs.md), and each count of the bugs |
| The setup, a limit or how the adapter works | [vllm.md](vllm.md) |
| A test or a measurement | [results.md](results.md), with the machine and the number of runs |
| A command, a tool or a version | This page |
| Something that users of the package notice | [CHANGELOG.md](../CHANGELOG.md) |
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
| [`SmolLM2-135M-Instruct`](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct) by Hugging Face | Apache 2.0 |
| [vLLM](https://github.com/vllm-project/vllm), only for the test of our package, with 151 Python packages in the versions of [`packages.txt`](../vllm_plugin/packages.txt) | Apache 2.0 for vLLM |
