# NoTattle

[![Verify](https://github.com/notattle/notattle/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/notattle/notattle/actions/workflows/verify.yml)

A plugin for [vLLM](https://github.com/vllm-project/vllm) that keeps the saved context of its users apart, with a block manager proved in [Rattle](https://github.com/anthropics/rattle).

vLLM saves what the model remembers of a prompt (the KV cache), and reuses it for the next prompt that starts with the same text. If a bug hands it to the wrong request, one user can see another user's data. NoTattle replaces the part of vLLM that decides who may reuse what, and that decision is proved for every input.

- Proved, and not only tested: if a change breaks one of the rules, the program does not build.
- One argument for `vllm serve`: there is no extra server and no list of users.
- Public text is still shared: all users can reuse a system prompt that you name.
- About the speed of plain vLLM: within 1% in tokens per second on [one Tesla T4](docs/results.md#speed-on-a-gpu).

NoTattle is a research project, so do not use it for real customers yet.

## Quick start

You need Linux on x86-64, Python 3.11 or newer, and an NVIDIA GPU with a driver for CUDA 13. It also works [on a CPU](docs/vllm.md#set-it-up).

```sh
pip install notattle-vllm
NOTATTLE_PUBLIC=system.txt vllm serve HuggingFaceTB/SmolLM2-135M-Instruct --scheduler-cls notattle_vllm.NoTattleScheduler
```

`system.txt` has the system prompt that all users may share. Your backend sends the user's ID as `cache_salt` in each request:

```python
client.chat.completions.create(model=..., messages=..., extra_body={"cache_salt": "user-84213"})
```

[The setup page](docs/vllm.md) has a complete example, and says [what your backend has to do](docs/vllm.md#what-you-have-to-do).

## Why Rattle

A [study of 67 such bugs](https://arxiv.org/abs/2611.06138) in vLLM, SGLang and TensorRT-LLM found that 59 of them raised no error. A test finds such a bug only if somebody thought of the right order of cancels, failures and late messages.

Rattle is a language like Rust in which a function states its promises, and the compiler demands a proof of each one. This is a promise of `look`, which finds the blocks that a request can reuse:

```rattle
pub fn look(&self, user: &[u8], tokens: &[u32], most: usize) -> Vec<usize>
    ensures right {
        (k b : ℕ) → get_elem? result k ≡ Some b
        → (block : _) × (get_elem? self.now.blocks b ≡ Some block)
          × specs.Right user.now tokens.now ((k + 1) * self.now.size) block
    }
```

It says that each block in the answer is filled, belongs to this user or is public, and holds exactly the tokens of this request. That is true for all users, all texts and every state of the manager, and not only for the cases in a test.

The proofs also cover these rules, while many requests run at once:

- Memory that a request or running work still uses is never given away.
- Failed work never counts as finished, and a late message about old work changes nothing.
- Context from another vLLM process is used only for the same user and exactly the same text.

We planted 20 bugs, and the build refused each of them. Eight are our own versions of [real bugs in vLLM and SGLang](docs/planted-bugs.md#real-bugs-as-planted-bugs). In one of the eight, all our ordinary tests still passed.

The proof covers the block manager. The Python adapter is tested, and vLLM itself is trusted. [The claims](docs/proofs.md) say exactly where the line is.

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
| [Tests and speed](docs/results.md) | Results on CPUs and GPUs |
| [Roadmap](docs/roadmap.md) | What is done and what comes next |
| [Development guide](docs/development.md) | How to build, test, change and release it |
| [Structure and names](docs/structure.md) | Where things go and what they are called |

## Help

Anybody can [open an issue](https://github.com/notattle/notattle/issues), and [CONTRIBUTING.md](CONTRIBUTING.md) says how to help. If you found a way to see another user's data, please [report it privately](SECURITY.md).

NoTattle is under the [Apache License 2.0](LICENSE). The build [downloads other projects](docs/development.md#downloads) with their own licenses.
