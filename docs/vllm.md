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
- First, only Ana's 8 requests ran. Then all 32 ran, and we cancelled 8 of them, each while the model was computing. The other 24 answers had the same tokens with both managers. Ben sends the same beginning as Ana. Ana's requests reused 96 or 128 tokens each. Ben's first request reused 0, and his later ones waited for it and reused its blocks.
- We cancelled the first request of each user in its first step, while others waited for it. The other 28 requests all finished, with the same tokens as with vLLM's own manager.
- We sent 8 requests with a beginning of 900 tokens, and vLLM read at most 128 tokens of a request in each step. The later requests of each user waited over several steps, and then reused 896 tokens.
- A separate record in the test noted who wrote each block last. Each reused block was written for the same user, no block of a running step was given away, and at the end all blocks were free again.

## Speed

We ran the speed comparison three times on GitHub's machines, with five rounds each. This is the difference to vLLM's own manager:

| | Smallest | Largest |
|---|---|---|
| Scheduler time for each step, median | +0.11 ms | +0.16 ms |
| Scheduler time for each step, mean | +0.12 ms | +0.20 ms |
| Scheduler time, slowest 1% from | +1.2 ms | +2.4 ms |
| Tokens per second, empty cache | -1.2% | +2.0% |
| Tokens per second, filled cache | -0.7% | +2.3% |

So the speeds are about the same. Our target was at most 1 ms more for each step. The median step meets it, and the slowest 1% do not. Those are the steps in which many requests start at once, because the adapter asks the manager about each one over a pipe. The scheduler time is all the time that vLLM's scheduler takes for a step, with every question to a block manager.

## Requests that wait

When the 32 requests arrive together and the cache is empty, vLLM's own manager lets a request share a block that another request is still filling. Our manager lets nobody find a block before it is filled. Instead, it tells a request to wait if a running request of the same user, or one with a public block there, will fill the next block of its text. vLLM then asks again at the next step. Both managers reuse 2,688 prompt tokens in this round, and 3,328 in the next one. Before we added the wait, ours reused 0 in the first round, and vLLM was 7% to 37% slower with it.

This is the median time to the first token with an empty cache, in the three runs:

| | vLLM's own manager | NoTattle |
|---|---|---|
| The first request of each user | 968, 587 and 1,278 ms | 358, 214 and 456 ms |
| The requests that wait for it | 966, 585 and 1,276 ms | 985, 585 and 1,261 ms |

The first requests are faster, because their step has less to read. In one of the three runs, the requests that wait were 19 ms slower.

## The users in this test

vLLM's own manager also kept Ana and Ben apart in this test, because both managers get the user from `cache_salt`. The difference is that ours has a proof for its part.
