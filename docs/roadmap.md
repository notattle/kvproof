# Roadmap

## Done

- A proved block manager for many requests at once, with cancelled and late ones, which works inside vLLM
- Requests with the same beginning that arrive together wait for the first one, so they reuse its work also with an empty cache
- A package for vLLM: one install, one argument for `vllm serve`, no extra server, and no setup for a new user. The operator names a shared system prompt once, and all users can reuse it
- Tests of that package on one NVIDIA GPU, with [the speed](results.md#speed-on-a-gpu) and a look at the real cache memory
- Releases on PyPI that no person uploads by hand, [one command](development.md#support-a-new-vllm-version) that tries another vLLM version, and a weekly look for a new one
- [A test](results.md#what-the-time-of-an-answer-tells) of what a user can learn about others from the time that an answer takes
- Two steps of a request at once in vLLM ("async scheduling"), which is how vLLM starts by default
- [Transfers](vllm.md#two-vllm-processes-that-share-the-work) of saved context between two vLLM processes, one that reads the prompt and one that writes the answer, tested on two GPUs, with [the speed](results.md#speed-with-two-gpus)
- A proof that a receiver never uses a message of a sender twice
- [One main promise](proofs.md#the-main-promise) over all events: work reads only context of its own user or of the operator's public text. A function that does something else cannot be added by mistake, because the build refuses it

## Next

The first version is [on PyPI](https://pypi.org/project/notattle-vllm/). Now we want to learn from people who try it. If you run vLLM or SGLang for many customers, please [open an issue](https://github.com/notattle/notattle/issues) and tell us what would stop you from using this.

## Long term

We want everybody who runs vLLM for many customers to be able to reuse saved context, and still have a proof that no customer gets the context of another one. The order of this list depends on what users ask for:

- A memory limit for each user, so that one user cannot push out the saved context of all others
- Entries that expire, for companies with rules about how long they keep data
- Messages that name their receiver, so that a second receiver refuses them too. For this, your backend has to tell the sender which receiver it chose. Another way is a sender that hands out its blocks itself (vLLM's push mode), which the package refuses today
- Less delay before the first token with small models and two processes, which [misses our target](results.md#speed-with-two-gpus) today
- More of what [the package refuses](vllm.md#limits) today, such as several GPUs for one model
- Tests with larger models and other GPUs
- Development on Macs with an Apple processor

## Our own engine

This project began with a small engine of its own, in which the proofs reached from a user's key to the response, except for the model's math and the network loop. It ran a small model on a CPU, one request at a time. We took it out to work only on the plugin. The tag [`own-engine`](https://github.com/notattle/notattle/tree/own-engine) has the last version, with its proofs and documents.
