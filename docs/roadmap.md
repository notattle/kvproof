# Roadmap

The block manager inside vLLM leads, because people can use it with the engine that they already run. Our own engine shows that the whole path from a key to a response can be proved, and it follows.

## Done

- A cache in which only the owner finds a private entry, with deletion and wiping before memory is used again
- An engine that reuses saved context, and a Llama model that runs on the CPU
- An HTTP server with keys and streaming, with a real chat model
- A proved block manager for many requests at once, with cancelled and late ones, which also works inside vLLM
- Requests with the same beginning that arrive together wait for the first one, so an empty cache does not make vLLM slower
- A package for vLLM: one install, two arguments for `vllm serve`, no extra server, and no setup for a new user. The operator names a shared system prompt once, and all users can reuse it
- Tests of that package on one NVIDIA GPU, with [the speed](vllm.md#speed-on-a-gpu) and a look at the real cache memory

## Next

1. Async scheduling: vLLM plans the next step while the GPU still computes the last one. The package has to turn that off, which costs up to a third of the speed with a very small model. With it, a request can have two steps at the same time, and the proofs have to cover that.
2. A real transfer of saved context between two vLLM processes, with cancels and late messages.
3. A memory limit for each user, entries that expire, and a test of what timing still tells about other users.

## Later

- In our own engine: a benchmark against vLLM, faster math, small shared pages, many requests in one step, smaller number formats and a GPU
- Development on Macs with an Apple processor

If you run vLLM or SGLang for many customers, please [open an issue](https://github.com/notattle/notattle/issues) and tell us what would stop you from using this.
