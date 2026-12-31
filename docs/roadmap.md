# Roadmap

## Done

- A proved block manager for many requests at once, with cancelled and late ones, which works inside vLLM
- Requests with the same beginning that arrive together wait for the first one, so an empty cache does not make vLLM slower
- A package for vLLM: one install, one argument for `vllm serve`, no extra server, and no setup for a new user. The operator names a shared system prompt once, and all users can reuse it
- Tests of that package on one NVIDIA GPU, with [the speed](results.md#speed-on-a-gpu) and a look at the real cache memory
- Two steps of a request at once in vLLM ("async scheduling"), which is how vLLM starts by default
- [Transfers](vllm.md#two-vllm-processes-that-share-the-work) of saved context between two vLLM processes, one that reads the prompt and one that writes the answer, tested on two GPUs, with [the speed](results.md#speed-with-two-gpus)

## Next: a first version to try

This is the smallest version that we would ask others to use (the MVP). It is ready when these three things are done:

1. A release on PyPI, so that one `pip install` is enough and nobody has to build the package.
2. A clear way to support the next vLLM version. This is done: [the guide](development.md#support-a-new-vllm-version) has one command that tries another version, and GitHub looks for a new one each week. The package works only with vLLM 0.36.0 today.
3. A small test of what a user can learn about others from the time that an answer takes. This is done: [the results](results.md#what-the-time-of-an-answer-tells) are on the page with the tests.

## Long term

We want everybody who runs vLLM for many customers to be able to reuse saved context, and still have a proof that no customer gets the context of another one. The order of this list depends on what users ask for:

- A memory limit for each user, so that one user cannot push out the saved context of all others
- Entries that expire, for companies with rules about how long they keep data
- Less delay before the first token with small models and two processes, which [misses our target](results.md#speed-with-two-gpus) today
- More of what [the package refuses](vllm.md#limits) today, such as several GPUs for one model
- Tests with larger models and other GPUs
- Development on Macs with an Apple processor

## Our own engine

This project began with a small engine of its own, in which the proofs reached from a user's key to the response, except for the model's math and the network loop. It ran a small model on a CPU, one request at a time. We took it out to work only on the plugin. The tag [`own-engine`](https://github.com/notattle/notattle/tree/own-engine) has the last version, with its proofs and documents.

If you run vLLM or SGLang for many customers, please [open an issue](https://github.com/notattle/notattle/issues) and tell us what would stop you from using this.
