# Roadmap

The order can change, because the benchmark can show that another step matters more.

## Done

- A cache in which only the owner finds a private entry, with deletion and wiping before memory is used again
- An engine that reuses saved context, and a Llama model that runs on the CPU
- An HTTP server with keys and streaming, with a real chat model
- A proved block manager for many requests at once, with cancelled and late ones, which also works inside vLLM

## Next

1. A benchmark against vLLM on the same CPU, then faster math with vectors and threads.
2. Faster first use in the block manager. Requests with the same beginning that arrive together could wait one step for the first one, instead of reading the same text again.
3. Small shared pages in our own engine, and removal of old entries with a memory limit for each user. This step also has entries that expire, and a test of what timing still tells about other users.
4. Many requests in one step, and long prompts that are read in parts.
5. Smaller number formats, and guessing several tokens ahead.
6. One GPU. Rattle cannot prove GPU code, so the GPU's math will be trusted, and a proved program on the CPU will decide which memory each request can use.

## Later

- A customer ID for each request, for apps that send all their customers under one key
- Development on Macs with an Apple processor
- Several GPUs, separate machines for reading and writing, context on disk, LoRA, and forced output formats
