# The block manager inside vLLM

`plug` runs our block manager as a program beside vLLM 0.36.0, and `vllm_plugin/notattle_vllm.py` connects the two. It uses vLLM's own option for a different scheduler, so none of vLLM's files change:

```python
LLM(model, scheduler_cls=NoTattleScheduler, block_size=32, async_scheduling=False)
```

vLLM cannot use a block that our manager did not give it, for two reasons. vLLM's own block pool is never created, so there is no other place to get a block from. And before each step, the adapter compares the blocks that vLLM is about to use with the manager's answers, and stops with an error if they differ.

The user is the request's `cache_salt`, and a request without one is refused. The adapter also refuses to start with, or refuses a request that has: a KV connector (transfers between machines), speculative decoding, LoRA, async scheduling, pipeline or data parallelism, cache events, images or other media, prompt embeddings, and models with anything but one kind of full attention.

## Results

We ran vLLM 0.36.0 on a CPU with SmolLM2-135M-Instruct, once with vLLM's own block manager and once with ours.

- 32 requests of four users ran at once, at temperature 0. In 10 rounds, all answers had the same tokens with both managers.
- First, only Ana's 8 requests ran. Then all 32 ran, and we cancelled 8 of them, each while the model was computing. The other 24 answers had the same tokens with both managers. Ben sends the same beginning as Ana. Ana's requests reused 96 or 128 tokens each, and Ben's reused 0 from her.
- A separate record in the test noted who wrote each block last. Each reused block was written for the same user, no block of a running step was given away, and at the end all blocks were free again.

We ran the speed comparison five times: three times on Modal, once on a Mac with an Intel i9 and once on a GitHub machine. This is the difference to vLLM's own manager:

| | Smallest | Largest |
|---|---|---|
| Scheduler time for each step, median | +0.03 ms | +0.22 ms |
| Scheduler time for each step, mean | +0.11 ms | +0.28 ms |
| Scheduler time, slowest 1% from | +1.9 ms | +5.0 ms |
| Tokens per second, empty cache | -7% | -37% |
| Tokens per second, filled cache | -3% | +15% |

Our target was at most 1 ms more for each step. The median step meets it, and the slowest 1% do not. Those are the steps in which many requests start at once, because the adapter asks the manager about each one over a pipe. The scheduler time is all the time that vLLM's scheduler takes for a step, with every question to a block manager.

With an empty cache, NoTattle is slower because of one of its rules. When the 32 requests arrive together, vLLM's own manager lets a request share a block that another request is still filling, and reuses 2,688 prompt tokens. Our manager lets nobody find a block before it is filled, so it reuses 0 of them in that round. In the next round, both reuse 3,328 tokens, and the speeds are about the same. So the cost appears when many requests with the same beginning arrive at the same moment and nobody sent that beginning before.

vLLM's own manager also kept Ana and Ben apart in this test, because both managers get the user from `cache_salt`. The difference is that ours has a proof for its part.
