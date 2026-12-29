# Roadmap

The block manager inside vLLM leads, because people can use it with the engine that they already run. Our own engine shows that the whole path from a key to a response can be proved, and it follows.

## Done

- A cache in which only the owner finds a private entry, with deletion and wiping before memory is used again
- An engine that reuses saved context, and a Llama model that runs on the CPU
- An HTTP server with keys and streaming, with a real chat model
- A proved block manager for many requests at once, with cancelled and late ones, which also works inside vLLM

## Next

1. No slowdown with an empty cache. Requests with the same beginning that arrive together will wait for the first one, instead of reading the same text again.
2. Simple to use: one install, two arguments for `vllm serve`, and no extra server. The backend sends the user's ID with each request, so a new user needs no setup. The operator names a shared system prompt once, and all users can reuse it.
3. The block manager in vLLM on one GPU. Rattle cannot prove GPU code, so the GPU stays trusted, and the proved program decides which memory each request can use.
4. A real transfer of saved context between two vLLM processes, with cancels and late messages.
5. A memory limit for each user, entries that expire, and a test of what timing still tells about other users.

## Later

- In our own engine: a benchmark against vLLM, faster math, small shared pages, many requests in one step, smaller number formats and a GPU
- Development on Macs with an Apple processor

If you run vLLM or SGLang for many customers, please [open an issue](https://github.com/notattle/notattle/issues) and tell us what would stop you from using this.
