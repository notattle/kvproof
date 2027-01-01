# NoTattle

[![Verify](https://github.com/notattle/notattle/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/notattle/notattle/actions/workflows/verify.yml) [![PyPI](https://img.shields.io/pypi/v/notattle-vllm)](https://pypi.org/project/notattle-vllm/)

**Your KV cache shouldn't tattle on your users.**

NoTattle is a plugin that keeps the users of a [vLLM](https://github.com/vllm-project/vllm) server private from each other. Its block manager, proved in [Rattle](https://github.com/anthropics/rattle), decides which request may reuse which saved context. The proof shows that it never hands one user's private context to another, whatever happens in between.

- **Proved for every input.** If a change breaks a rule, the program does not build.
- **Tried with 26 planted bugs.** The compiler refused all 26.
- **One argument for `vllm serve`.** No extra server or user list.
- **Almost free.** The throughput was within 1% of plain vLLM on [one Tesla T4](docs/results.md#speed-on-a-gpu).

> Use it with caution. Rattle is a research preview with known holes, and its authors advise against production use. Read [what we trust](docs/proofs.md#what-we-trust) first.

## The problem

vLLM saves what the model remembers of a prompt (the KV cache), and reuses it for the next prompt that starts with the same text. If a bug hands it to the wrong request, one user gets an answer from another user's data. Usually nobody notices: in a [study of 67 cache bugs](https://arxiv.org/abs/2611.06138) in vLLM, SGLang and TensorRT-LLM, 59 raised no error.

vLLM's own protection is `cache_salt`, a label for each user. But [several parts of vLLM lost it](https://github.com/vllm-project/vllm/issues/53194), and some bugs leak despite it. [One is still open](https://github.com/vllm-project/vllm/issues/67065). Two vLLM processes share the work, and Ben's request asks for two answers about his door code, 9358. Every salt is right, and the backend makes no mistakes:

| With the right `cache_salt` | First answer to Ben | Second answer to Ben |
|---|---|---|
| vLLM 0.36.0 | 9358 | **4071**, Ana's code |
| vLLM with NoTattle | 9358 | **9358** |

vLLM frees Ben's saved context after the first answer read it. Ana's text lands there, and the second answer reads it. NoTattle never uses a transfer twice, and that is proved. [Our test](vllm_plugin/demo.py) has a small cache and a slow second answer. Ben got Ana's code in 2 of 8 tries.

## Quick start

You need Linux on x86-64, Python 3.11 or newer, and an NVIDIA GPU with a driver for CUDA 13. Without a GPU, follow [the setup page](docs/vllm.md#set-it-up).

```sh
pip install notattle-vllm
echo "You are a helpful assistant." > system.txt
NOTATTLE_PUBLIC=system.txt vllm serve HuggingFaceTB/SmolLM2-135M-Instruct \
  --scheduler-cls notattle_vllm.NoTattleScheduler
```

All users share the saved context of `system.txt`, and nothing else. Your backend names the user with `cache_salt` in each request:

```python
client.chat.completions.create(
    model=..., messages=...,
    extra_body={"cache_salt": "user-84213"},
)
```

## What is proved

In Rattle, a language like Rust, functions state promises, and the compiler demands proofs. These hold for every input and any sequence of events, also after cancels, failures, late messages and transfers:

| Promise | In plain words |
|---|---|
| [Only allowed context](docs/proofs.md#the-main-promise) (the main promise) | Work reads only saved context of its own user, or the operator's public text |
| [Only once](docs/proofs.md#the-main-promise) | No message between two vLLM processes starts two transfers |
| [Right content](docs/proofs.md#what-else-is-proved) | A request reuses only context with exactly its own text, compared token by token |
| [Safe reading](docs/proofs.md#what-else-is-proved) | No message makes the block manager panic or run forever |

They are about the block manager, and hold if vLLM does [what we trust it for](docs/proofs.md#what-the-main-promise-trusts-vllm-for).

| Part | Status |
|---|---|
| The block manager | Proved in Rattle |
| The Python adapter for vLLM | Tested |
| vLLM, the model, the hardware | Trusted |

[The claims](docs/proofs.md) list every rule and limit.

## Tests and speed

With a real `vllm serve`:

- **Answers:** all 100 had the same tokens as with plain vLLM.
- **Speed:** with 64 requests and a filled cache, both wrote 317 tokens per second. With an empty cache, the first token came 7% later.
- **Timing:** from answer times, a user guessed another user's private text no better than a coin.

## Check it yourself

With Docker on x86-64, this checks every proof, runs the tests and plants the bugs:

```sh
docker build -t notattle .
docker run --rm --shm-size 2g notattle
```

Try to get [a bug of your own](docs/planted-bugs.md) past the compiler.

## Documentation

| Page | Contents |
|---|---|
| [Setup and limits](docs/vllm.md) | How to run it, and what does not work |
| [The claims](docs/proofs.md) | What is proved, tested and trusted |
| [The planted bugs](docs/planted-bugs.md) | Each bug, and how the build refuses it |
| [Tests and speed](docs/results.md) | Results on CPUs and GPUs |
| [Roadmap](docs/roadmap.md) | What is done and what comes next |
| [Development guide](docs/development.md) | How to build, test, change and release it |
| [Structure and names](docs/structure.md) | Where things go |

## Help

[Open an issue](https://github.com/notattle/notattle/issues) for anything wrong or missing, or [help us](CONTRIBUTING.md). Please [report security problems privately](SECURITY.md).

[Apache License 2.0](LICENSE)
