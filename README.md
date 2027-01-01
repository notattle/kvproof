# NoTattle

[![Verify](https://github.com/notattle/notattle/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/notattle/notattle/actions/workflows/verify.yml)

A plugin for [vLLM](https://github.com/vllm-project/vllm) that keeps the saved context of its users apart, with a block manager proved in [Rattle](https://github.com/anthropics/rattle).

vLLM saves what the model remembers of a prompt (the KV cache), and reuses it for the next prompt that starts with the same text. If a bug hands it to the wrong request, one user can see another user's data. NoTattle replaces the part of vLLM that decides who may reuse what, and that decision is proved for every input.

- Proved: if a change breaks a rule, the program does not build.
- One argument for `vllm serve`: no extra server and no list of users.
- All users can still share a system prompt that you name.
- About as fast as plain vLLM in [our tests](#tests-and-speed).

Use it with caution. Rattle is a research preview with known holes, and [its authors](https://github.com/anthropics/rattle) advise against production use. Read [what we trust](docs/proofs.md#what-we-trust) first.

## Quick start

You need Linux on x86-64, Python 3.11 or newer, and an NVIDIA GPU with a driver for CUDA 13. Without a GPU, vLLM needs another package, so follow [the setup page](docs/vllm.md#set-it-up).

```sh
pip install notattle-vllm
echo "You are a helpful assistant." > system.txt
NOTATTLE_PUBLIC=system.txt vllm serve HuggingFaceTB/SmolLM2-135M-Instruct --scheduler-cls notattle_vllm.NoTattleScheduler
```

All users may share the text in `system.txt`. Your backend sends the user's ID as `cache_salt` in each request:

```python
client.chat.completions.create(model=..., messages=..., extra_body={"cache_salt": "user-84213"})
```

The setup page also says [what your backend has to do](docs/vllm.md#what-you-have-to-do).

## Why Rattle

vLLM already has `cache_salt`, a label that keeps users apart. But a label does not help if memory is reused too early, as in [one past bug](https://github.com/vllm-project/vllm/security/advisories/GHSA-4whr-rc7m-8h52). NoTattle uses the same label, and proves the code that gives out the memory.

A [study of 67 such bugs](https://arxiv.org/abs/2611.06138) in vLLM, SGLang and TensorRT-LLM found that 59 of them raised no error.

In Rattle, a language like Rust, each function states its promises, and the compiler demands a proof. This one is about reusing blocks:

```rattle
pub fn look(&self, user: &[u8], tokens: &[u32], most: usize) -> Vec<usize>
    ensures right {
        (k b : ℕ) → get_elem? result k ≡ Some b
        → (block : _) × (get_elem? self.now.blocks b ≡ Some block)
          × specs.Right user.now tokens.now ((k + 1) * self.now.size) block
    }
```

It says that each block in the answer is filled, belongs to this user or is public, and holds exactly the tokens of this request. That is true for every user, text and state.

The proofs also cover these rules:

- Memory that a request or running work still uses is never given away.
- Failed work never counts as finished, and a late message about old work changes nothing.
- Context from another vLLM process is used only for the same user and exactly the same text.

We planted 20 bugs, and the build refused each of them. Eight are our own versions of [real bugs in vLLM and SGLang](docs/planted-bugs.md#real-bugs-as-planted-bugs). Our ordinary tests missed one of the eight.

The proof covers the block manager. The Python adapter is tested, and vLLM itself is trusted. [The claims](docs/proofs.md) say exactly where the line is.

## Tests and speed

We test the rest with a real `vllm serve`, on CPUs and Tesla T4 GPUs:

- Same answers: all 100 had the same tokens as with plain vLLM.
- Real memory: in 201 steps, vLLM wrote only to blocks that the manager gave it.
- Timing: from answer times, a user guessed another user's private text no better than a coin.
- Speed: with a 1.7B model on one T4, 64 requests at once and a filled cache, both wrote 317 tokens per second. With an empty cache, the first token came 7% later.

[All results](docs/results.md)

## Check the proofs yourself

With Docker on an x86-64 computer, this checks every proof, runs the tests and plants the bugs:

```sh
docker build -t notattle .
docker run --rm --shm-size 2g notattle
```

## Documentation

| Page | Contents |
|---|---|
| [Setup and limits](docs/vllm.md) | How to run it with `vllm serve` |
| [What is proved, and what is not](docs/proofs.md) | Every rule, what we trust, and what is not covered |
| [The planted bugs](docs/planted-bugs.md) | Each bug, and how the build refuses it |
| [Tests and speed](docs/results.md) | All results |
| [Roadmap](docs/roadmap.md) | What is done and what comes next |
| [Development guide](docs/development.md) | How to build, test, change and release it |
| [Structure and names](docs/structure.md) | Where things go and what they are called |

## Help

Anybody can [open an issue](https://github.com/notattle/notattle/issues), and [CONTRIBUTING.md](CONTRIBUTING.md) says how to help. If you found a way to see another user's data, please [report it privately](SECURITY.md).

NoTattle is under the [Apache License 2.0](LICENSE).
