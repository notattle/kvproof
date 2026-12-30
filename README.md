# NoTattle

[![Verify](https://github.com/notattle/notattle/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/notattle/notattle/actions/workflows/verify.yml)

NoTattle is an LLM engine that is built so that it cannot mix up its users' data. Other engines test for that. NoTattle proves it, and a change that breaks one of the proved rules does not build.

An LLM engine saves what the model remembers of a prompt, so that the model does not have to read the same text twice. This saved context is called the KV cache. If the engine gives it to the wrong request, one user can see another user's data. In NoTattle, a computer checked a proof that a request only gets context from its own user or from public entries, and that its answer is made only from that request.

NoTattle is a research project, and not a replacement for a production engine. It runs a small chat model, SmolLM2-135M-Instruct, on a CPU, one request at a time. The model's math and the network loop are only tested, and not proved. The [list of claims](docs/proofs.md) says exactly what is proved, what is only tested, what we trust and what is not covered.

## Why this matters

Serving engines reuse memory between users for speed. A bug there can show one user's data to another, and usually causes no error. A [paper from December 2026](https://arxiv.org/abs/2611.06138) studied 67 such bugs in vLLM, SGLang and TensorRT-LLM, and 59 of them raised no error. In October 2026, [Cloudflare reported](https://blog.cloudflare.com/kv-cache-exposure-remediation/) 155 responses that were affected by a bug that put data from other customers' requests into answers.

An operator with many customers can share one engine and rely on its tests, turn off the reuse of context, or run a separate engine for each customer. NoTattle works toward a fourth choice: share the engine, and have a proof that the customers stay apart.

## What is proved

- Only the owner of a saved context can reuse it, unless the operator made it public.
- Two texts count as the same only if every token is the same. Hashes are not enough.
- In our cache, deleted data is overwritten before its memory is used again.
- A prompt that is refused never reaches the model, and changes nothing.
- A response is made only from its own request.
- While many requests run at once, the block manager never gives away memory that a request or running work still uses. Failed work never counts as finished. A new request only waits for a running one of the same user, or for public text. Only the text that the operator names is public. The engine does not use the block manager yet, but it works [inside vLLM](docs/vllm.md).

The code and its proofs are written in [Rattle](https://github.com/anthropics/rattle), a language like Rust that refuses to build a program until its promises are proved. To see whether this works, we planted 33 bugs, and the build refused each of them. Eight are our own versions of [real bugs in vLLM and SGLang](docs/planted-bugs.md#real-bugs-as-planted-bugs).

## Use it with vLLM

The proved block manager also comes as a package for [vLLM](https://github.com/vllm-project/vllm), a widely used engine. You add two arguments to `vllm serve`, and your backend sends the user's ID with each request. vLLM itself is not proved. [The setup](docs/vllm.md) takes a few steps, and we tested it on CPUs and on one kind of GPU.

## Try it

You need Docker on Linux or on a Mac, and an x86-64 processor (Intel or AMD). Macs with an Apple processor are [untested and need work](docs/development.md#computers-that-do-not-work-yet). This builds everything from nothing, checks every proof, runs the tests and plants the bugs:

```sh
docker build -t notattle .
docker run --rm --shm-size 2g notattle
```

To chat with the model or start the server, see [the server](docs/server.md).

## Read more

| Page | Contents |
|---|---|
| [What is proved, and what is not](docs/proofs.md) | The threats, every rule and where it is in the code, and the limits of the proofs |
| [The planted bugs](docs/planted-bugs.md) | Each bug, the rule that it breaks, and whether the tests catch it |
| [NoTattle for vLLM](docs/vllm.md) | How to set it up with `vllm serve`, its limits, tests and speeds |
| [Roadmap](docs/roadmap.md) | What is done and what comes next |
| [Development guide](docs/development.md) | How to build, test and change the code |
| [Structure and names](docs/structure.md) | Where things go and what they are called |

## Help

Anybody can [open an issue](https://github.com/notattle/notattle/issues). If you found a way to see another user's data, please [report it privately](SECURITY.md). [CONTRIBUTING.md](CONTRIBUTING.md) says how to help.

## License

The files in this repository are under the [Apache License 2.0](LICENSE). The build downloads other projects with their own licenses, and [the development guide](docs/development.md#downloads) lists them.
