# Roadmap

## Done

- A proved block manager for many requests at once, with cancelled and late ones, which works inside vLLM
- Requests with the same beginning that arrive together wait for the first one, so an empty cache does not make vLLM slower
- A package for vLLM: one install, one argument for `vllm serve`, no extra server, and no setup for a new user. The operator names a shared system prompt once, and all users can reuse it
- Tests of that package on one NVIDIA GPU, with [the speed](vllm.md#speed-on-a-gpu) and a look at the real cache memory
- Two steps of a request at once in vLLM ("async scheduling"), which is how vLLM starts by default
- [Transfers](vllm.md#two-vllm-processes-that-share-the-work) of saved context between two vLLM processes, one that reads the prompt and one that writes the answer, tested on two GPUs, with [the speed](vllm.md#speed-with-two-gpus)

## Next

1. A memory limit for each user, entries that expire, and a test of what timing still tells about other users.

## Later

- Development on Macs with an Apple processor

## Our own engine

This project began with a small engine of its own, in which the proofs reached from a user's key to the response, except for the model's math and the network loop. It ran a small model on a CPU, one request at a time. We took it out to work only on the plugin. The tag [`own-engine`](https://github.com/notattle/notattle/tree/own-engine) has the last version, with its proofs and documents.

If you run vLLM or SGLang for many customers, please [open an issue](https://github.com/notattle/notattle/issues) and tell us what would stop you from using this.
