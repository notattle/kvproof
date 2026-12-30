---
name: check-notattle
description: Build, test or fully verify NoTattle in Docker. Use after a change to code, proofs, tests, bugs or verify.sh, or when somebody wants to try the project for the first time.
---

# Check NoTattle

1. Make sure that Docker runs: `docker info`. It needs about 12 GB of memory and an x86-64 processor.
2. If there is no image with the name `notattle`, build it: `docker build -t notattle .`
3. After a small change, check only the crates that changed and the crates that use them. `cache` is used by `engine`, `engine` by `server`, and `blocks` by `plug`.

   ```sh
   docker run --rm --shm-size 2g -v "$PWD":/work/notattle -v notattle-build:/root/.cache notattle \
     bash -c 'bazel build //blocks //plug && bazel test --test_output=all //blocks:blocks_test'
   ```

4. Before a commit that changes code or proofs, verify everything on a copy: `docker build -t notattle . && docker run --rm --shm-size 2g notattle`. It takes long, so run it in the background and save its output.
5. If you changed a document, a count or a crate, also run `bash verify.sh docs`.
6. Report the exit status, the first step that failed and its output. A run that did not reach `verify: all steps gave the expected result` did not pass.

To run one part, use `docker run --rm --shm-size 2g notattle bash verify.sh PART`. A part that passed is no complete verification.

Do not run `verify.sh` in a container that shares the working folder, because it edits files there.
