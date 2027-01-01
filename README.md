# NoTattle

[![Verify](https://github.com/notattle/notattle/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/notattle/notattle/actions/workflows/verify.yml) [![PyPI](https://img.shields.io/pypi/v/notattle-vllm)](https://pypi.org/project/notattle-vllm/)

**Your KV cache shouldn't tattle on your users.**

NoTattle is a plugin that gives [vLLM](https://github.com/vllm-project/vllm) a block manager proved in [Rattle](https://github.com/anthropics/rattle). The block manager decides which request may reuse which saved context, and a mathematical proof shows that it never hands one user's private context to another.

- **Proved for every input.** If a change breaks a rule, the program does not build.
- **Tried with 20 planted bugs.** The compiler refused all 20.
- **One argument for `vllm serve`.** There is no extra server and no list of users.
- **Almost free.** The throughput was within 1% of plain vLLM on [one Tesla T4](docs/results.md#speed-on-a-gpu).

> Use it with caution. Rattle is a research preview with known holes, and its authors advise against production use. Read [what we trust](docs/proofs.md#what-we-trust) first.

## The problem

vLLM saves what the model remembers of a prompt (the KV cache), and reuses it for the next prompt that starts with the same text. If a bug hands it to the wrong request, one user gets an answer from another user's data. Usually nobody notices: in a [study of 67 cache bugs](https://arxiv.org/abs/2611.06138) in vLLM, SGLang and TensorRT-LLM, 59 raised no error.

For example, Ana's door code is 4071, and Ben's is 9358. Ben asks for his own, but our backend mixed up a message between two vLLM processes:

| | Ben's answer |
|---|---|
| vLLM | Your door code is **4071** |
| vLLM with NoTattle | Your door code is **9358** |

The answers are real, and [you can repeat them](vllm_plugin/demo.py). We made the mistake on purpose. vLLM trusts such a message, and NoTattle checks it.

## Quick start

You need Linux on x86-64, Python 3.11 or newer, and an NVIDIA GPU with a driver for CUDA 13. Without a GPU, follow [the setup page](docs/vllm.md#set-it-up), because vLLM needs another package there.

```sh
pip install notattle-vllm
echo "You are a helpful assistant." > system.txt
NOTATTLE_PUBLIC=system.txt vllm serve HuggingFaceTB/SmolLM2-135M-Instruct \
  --scheduler-cls notattle_vllm.NoTattleScheduler
```

All users share the saved context of `system.txt`, and nothing else. Your backend says who the user is, with `cache_salt` in each request:

```python
client.chat.completions.create(model=..., messages=..., extra_body={"cache_salt": "user-84213"})
```

## How the proof works

In Rattle, a language like Rust, a function states its promises, and the compiler demands a proof of each one. This is the promise of the function that finds saved context for a request:

```rattle
pub fn look(&self, user: &[u8], tokens: &[u32], most: usize) -> Vec<usize>
    ensures right {
        (k b : ℕ) → get_elem? result k ≡ Some b
        → (block : _) × (get_elem? self.now.blocks b ≡ Some block)
          × specs.Right user.now tokens.now ((k + 1) * self.now.size) block
    }
```

In words: each block that it returns is filled, belongs to this user or is public, and holds exactly the text of this request. More promises cover cancels, failures, late messages and transfers between two vLLM processes.

| Part | Status |
|---|---|
| The block manager | Proved in Rattle |
| The Python adapter for vLLM | Tested |
| vLLM, the model, the hardware | Trusted |

[The claims](docs/proofs.md) list every rule and every limit.

## Why not just `cache_salt`?

It keeps users apart, as long as the code that gives out the memory has no bug. A salt does not help if memory is reused too early, as in [one past bug](https://github.com/vllm-project/vllm/security/advisories/GHSA-4whr-rc7m-8h52). NoTattle uses the same salt, and proves that code.

## Tests and speed

With a real `vllm serve`:

- **Answers:** all 100 had the same tokens as with plain vLLM.
- **Speed:** with 64 requests and a filled cache, both wrote 317 tokens per second. With an empty cache, the first token came 7% later.
- **Timing:** from answer times, a user guessed another user's private text no better than a coin.

See [all results](docs/results.md).

## Check it yourself

With Docker on an x86-64 computer, this checks every proof, runs the tests and plants the bugs:

```sh
docker build -t notattle .
docker run --rm --shm-size 2g notattle
```

Then try to get [a bug of your own](docs/planted-bugs.md) past the compiler.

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
