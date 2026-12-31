# NoTattle

[![Verify](https://github.com/notattle/notattle/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/notattle/notattle/actions/workflows/verify.yml)

NoTattle is a plugin for [vLLM](https://github.com/vllm-project/vllm), a widely used program that serves large language models. It decides which saved context a request may reuse, and a computer checked the proof that it never picks another user's.

vLLM saves what the model remembers of a prompt, so that the model does not have to read the same text twice. This saved context is called the KV cache. If it goes to the wrong request, one user can see another user's data. With NoTattle, a user reuses only their own saved context and the public text that you name. Other tools test for that. NoTattle proves it, and a change that breaks one of the proved rules does not build.

You keep `vllm serve` and add one argument. Your backend sends the user's ID with each request. There is no extra server, no list of users, and no setup for a new user.

NoTattle is a research project. The proof covers the program that hands out the memory blocks, and not vLLM itself, which reads and writes the data in them. The [list of claims](docs/proofs.md) says exactly what is proved, what is only tested, what we trust and what is not covered.

## Set it up

You need Linux on an x86-64 processor, Python 3.11 or newer, and an NVIDIA GPU with a driver for CUDA 13. It also works [without a GPU](docs/vllm.md#set-it-up). The file `system.txt` has the system prompt that all users share.

```sh
pip install notattle-vllm
NOTATTLE_PUBLIC=system.txt vllm serve HuggingFaceTB/SmolLM2-135M-Instruct --scheduler-cls notattle_vllm.NoTattleScheduler
```

In each request, your backend sends the ID of the user as `cache_salt`. [The setup page](docs/vllm.md) has a complete example, and [what you have to do](docs/vllm.md#what-you-have-to-do) to keep the IDs right.

## Why this matters

Serving engines reuse memory between users for speed. A bug there can show one user's data to another, and usually causes no error. A [paper from December 2026](https://arxiv.org/abs/2611.06138) studied 67 such bugs in vLLM, SGLang and TensorRT-LLM, and 59 of them raised no error. In October 2026, [Cloudflare reported](https://blog.cloudflare.com/kv-cache-exposure-remediation/) 155 responses that were affected by a bug that put data from other customers' requests into answers.

An operator with many customers can share one engine and rely on its tests, turn off the reuse of context, or run a separate engine for each customer. NoTattle works toward a fourth choice: share the engine, and have a proof that the customers' saved context stays apart.

## What is proved

These rules hold for the block manager, which is the part that runs inside vLLM:

- Only the user who owns a saved context can reuse it, unless the operator named its text as public.
- Two texts count as the same only if every token is the same. Hashes are not enough.
- While many requests run at once, memory that a request or running work still uses is never given away.
- Failed work never counts as finished, and a late message about old work changes nothing.
- Saved context that comes from another vLLM process is used only for the same user and exactly the same text.
- A new request only waits for a running one of the same user, or for public text.

The code and its proofs are written in [Rattle](https://github.com/anthropics/rattle), a language like Rust that refuses to build a program until its promises are proved. We planted 20 bugs, and the build refused each of them. Eight are our own versions of [real bugs in vLLM and SGLang](docs/planted-bugs.md#real-bugs-as-planted-bugs).

## Check the proofs yourself

You need Docker on Linux or on a Mac, and an x86-64 processor (Intel or AMD). Macs with an Apple processor are [untested and need work](docs/development.md#computers-that-do-not-work-yet). This checks every proof, runs the tests and plants the bugs:

```sh
docker build -t notattle .
docker run --rm --shm-size 2g notattle
```

## Read more

| Page | Contents |
|---|---|
| [NoTattle for vLLM](docs/vllm.md) | Setup, limits, tests and speeds |
| [What is proved, and what is not](docs/proofs.md) | The threats, every rule and where it is in the code, and the limits of the proofs |
| [The planted bugs](docs/planted-bugs.md) | Each bug, the rule that it breaks, and whether the tests catch it |
| [Roadmap](docs/roadmap.md) | What is done and what comes next |
| [Development guide](docs/development.md) | How to build, test and change the code |
| [Structure and names](docs/structure.md) | Where things go and what they are called |

## Help

Anybody can [open an issue](https://github.com/notattle/notattle/issues). If you found a way to see another user's data, please [report it privately](SECURITY.md). [CONTRIBUTING.md](CONTRIBUTING.md) says how to help.

## License

The files in this repository are under the [Apache License 2.0](LICENSE). The build downloads other projects with their own licenses, and [the development guide](docs/development.md#downloads) lists them.
