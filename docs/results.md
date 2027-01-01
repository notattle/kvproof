# Tests and speed

These are measurements, and no proofs. The proofs cover the block manager, and [the claims](proofs.md) list them. The tests here cover the rest: the Python adapter, and vLLM as it really runs with NoTattle.

- [On a CPU](#on-a-cpu), [on a GPU](#on-a-gpu), [two processes](#two-processes)
- [What the time of an answer tells](#what-the-time-of-an-answer-tells)
- [Speed on a GPU](#speed-on-a-gpu), [with two GPUs](#speed-with-two-gpus), [on a CPU](#speed-on-a-cpu)
- [The cost of waiting](#the-cost-of-waiting)

All of them use vLLM 0.36.0 and SmolLM2, with 135M or 1.7B parameters. GitHub repeats the CPU tests for each change to the code. The users in the tests are Ana and Ben.

## On a CPU

A real web server ([`web.py`](../vllm_plugin/web.py)):

- Ana sent a chat twice, and reused 0 and then 288 tokens. Ben sent the same chat, and reused only the 224 public tokens.
- 1,000 requests with 1,000 new IDs worked without setup, and each reused only the public tokens.
- 20 requests without an ID or with a wrong one got a status from 400 to 499, and the server went on.
- 4 requests that tried to call their own text public changed nothing for Ben.
- When we stopped the block manager, the next request got the status 500, and vLLM stopped with an error that names the reason.

The real cache memory ([`memory.py`](../vllm_plugin/memory.py)):

- In 201 steps with 32 requests at once, vLLM changed 3,865 blocks. The manager had given each of them to a request for the new tokens of a running step.
- Nothing changed after the end of a step, and no block went to a new use while a step still used it.
- We filled all blocks that a request did not have with NaN ("not a number"). All 11 answers stayed the same, so the model did not read them.
- The test makes three mistakes on purpose, and notices all of them: a wrong write, a wrong read, and a step that is reported as ended too early.

The same answers as vLLM's own manager ([`compare.py`](../vllm_plugin/compare.py) and [`cancel.py`](../vllm_plugin/cancel.py)):

- 32 requests of four users gave the same tokens in 10 rounds.
- With 8 of them cancelled while the model computed, the other 24 answers had the same tokens.
- vLLM's own manager also kept Ana and Ben apart here, because both managers get the user from `cache_salt`. The difference is the proof.

vLLM turns async scheduling off on a CPU. [`overlap.py`](../vllm_plugin/overlap.py) turns it on for these tests.

## On a GPU

We ran the same tests on one NVIDIA Tesla T4 with 16 GB on 2026-12-30, with the 135M model. All passed, also with `--no-async-scheduling`:

- In 201 steps, vLLM changed 3,914 blocks, and all of them were blocks for the new tokens of a running step.
- With all blocks of others hidden, 11 of 11 answers stayed the same.
- The web server gave the same results as on a CPU.
- All 100 whole answers had the same tokens as with vLLM's own manager.

On a GPU, vLLM ends a step when an event says that the new tokens arrived in normal memory. In the source of vLLM 0.36.0, that event comes after all writes of the step to the cache. The test reads the memory through a second queue of the GPU, and it noticed a late write that we made on purpose.

This is one kind of GPU. [How to run the tests](development.md#test-on-a-gpu) is in the development guide.

## Two processes

[`pair.py`](../vllm_plugin/pair.py) and [`pair_memory.py`](../vllm_plugin/pair_memory.py) test [two vLLM processes that share the work](vllm.md#two-vllm-processes-that-share-the-work). The results were the same on a CPU and on two Tesla T4 (2026-12-31). Since then, the block manager remembers the used messages, and the tests with a new sender and with two answers came later. We ran this version only on a CPU:

- All 24 answers of Ana and Ben were the same as with plain vLLM, and 7,872 tokens came from the sender.
- A message for another user, for another text, or used a second time was not accepted. The receiver read the prompt again and gave the right answer.
- 19 wrong messages all got the status 400.
- The sender's time ran out before the copy, its blocks went to Ben, and we switched off the receiver's own clock. With plain vLLM, Ana's answer then had words of Ben. With NoTattle the sender said no, and the receiver gave the right answer.
- 12 messages went to two receivers at once. Each time, one of them got the yes, and the other one read the prompt itself. All answers were right.
- The receiver used the messages of a new sender that took the place of a dead one.
- Cancels, failed and slow transfers, and the death of one process gave no wrong answer, and all blocks became free again.
- In 24 of 24 transfers between the GPUs, the receiver got exactly what the sender had. No block changed that a running step or transfer did not own.

### Two answers to one request

A request can ask for several answers with `n`. In vLLM 0.36.0, each answer then reads the same context from the sender, and the sender frees the blocks after the first read ([issue 67065](https://github.com/vllm-project/vllm/issues/67065), still open on 2026-12-31). In [`demo.py`](../vllm_plugin/demo.py), Ben asks for two answers that have to be the same, and Ana's text reaches the sender in between. Each request has the right `cache_salt`, and the backend makes no mistake. This is the result of 8 tries on a CPU:

| | vLLM | NoTattle |
|---|---|---|
| First answers that begin with the right code | 8 of 8 | 8 of 8 |
| Second answers that begin with the right code | 2 of 8 | 8 of 8 |
| Second answers with Ana's door code | 2 of 8 | 0 of 8 |
| Blocks that the sender gave away before they were read | 8 times | 0 times |

We chose the setting so that the error shows: a cache of 60 blocks, a receiver that writes one answer at a time, and a door code in the last block of the text, which vLLM uses again first. In an earlier try, in which the two reads came close together, plain vLLM gave the right code in all 10 requests with two answers, although its sender also gave blocks away too early. So these numbers do not say how often it happens in a normal setup.

With NoTattle, one of the two answers uses the message, and the other one reads the prompt again. To ask the manager about a message takes about 0.03 ms, also if it knows 1,024 senders.

### A mistake of the backend

Plain vLLM trusts the backend here. When our backend gave Ben the message of Ana's request on purpose, Ben's answer had words of Ana's text. This does not show that a normal setup leaks.

We also tested plain vLLM with transfers through normal memory (`"kv_buffer_device": "cpu"`) on the GPUs. When a part of a prompt ended in the middle of a block, 6 of 12 of Ben's answers were wrong, and none had words of Ana. We think that vLLM does not copy the rest of a block that is only partly filled. So NoTattle refuses this setting.

## What the time of an answer tells

A saved context makes an answer faster, so time can tell a secret. [`timing.py`](../vllm_plugin/timing.py) lets Ben guess. Before each try, a coin decides whether the thing is true, and Ben sees only how long his own request takes. He learns from 200 tries, and then guesses 200 others.

50% right means that he learns nothing, like guessing a coin. The range has the true number in 95 of 100 such tests. This is the result on a Tesla T4 with the 1.7B model:

| What Ben tries to find out | vLLM without the user's ID | vLLM with the ID | NoTattle |
|---|---|---|---|
| Did Ana send this private text before? | 100% (98% to 100%) | 52% (45% to 59%) | 48% (41% to 55%) |
| Does Ana send this private text now? | 98% (96% to 99%) | 52% (46% to 59%) | 52% (45% to 59%) |
| Is this start of a text public? | 98% (96% to 99%) | 46% (39% to 53%) | 98% (95% to 99%) |
| Is somebody else busy? | 99% (96% to 100%) | 100% (98% to 100%) | 100% (98% to 100%) |

And on a CPU with the 135M model, where each setting ran on its own machine:

| What Ben tries to find out | vLLM without the user's ID | vLLM with the ID | NoTattle |
|---|---|---|---|
| Did Ana send this private text before? | 100% (97% to 100%) | 44% (37% to 50%) | 46% (39% to 52%) |
| Does Ana send this private text now? | 98% (95% to 99%) | 52% (45% to 58%) | 51% (44% to 58%) |
| Is this start of a text public? | 100% (98% to 100%) | 46% (40% to 53%) | 90% (84% to 93%) |
| Is somebody else busy? | 100% (97% to 100%) | 100% (98% to 100%) | 97% (94% to 99%) |

- Ben could not find out what Ana wrote. vLLM hides it in this test as well as NoTattle does, if each request has the user's ID. NoTattle adds the proof about the blocks, and refuses a request without an ID.
- Ben can find out which text is public, because all users share it. If a system prompt has to stay secret, do not name it as public text.
- Ben can notice that the machine is busy.

The test does find leaks. When we gave all requests the same user on purpose, Ben guessed 200 of 200 right about Ana's text on the GPU.

Ben sends one request for each guess, and Ana sends at most one. With many more tries, a smaller difference can become visible.

## Speed on a GPU

vLLM as it comes and NoTattle on one Tesla T4, both with async scheduling ([`speed.py`](../vllm_plugin/speed.py)). Each request has 500 tokens and gets an answer of 128. Each number is the median of three runs.

Tokens per second:

| Requests at once, cache | Model | vLLM as it comes | NoTattle | Difference |
|---|---|---|---|---|
| 1, empty | 1.7B | 47 | 47 | +0.5% |
| 1, filled | 1.7B | 48 | 47 | -0.5% |
| 16, empty | 1.7B | 216 | 215 | -0.4% |
| 16, filled | 1.7B | 242 | 242 | +0.0% |
| 64, empty | 1.7B | 292 | 291 | -0.3% |
| 64, filled | 1.7B | 317 | 317 | -0.1% |
| 1, empty | 135M | 336 | 335 | -0.1% |
| 1, filled | 135M | 345 | 344 | -0.2% |
| 16, empty | 135M | 1,568 | 1,553 | -1.0% |
| 16, filled | 135M | 1,796 | 1,785 | -0.6% |
| 64, empty | 135M | 2,210 | 2,204 | -0.3% |
| 64, filled | 135M | 2,431 | 2,414 | -0.7% |

Median time to the first token:

| Requests at once, cache | Model | vLLM as it comes | NoTattle | Difference |
|---|---|---|---|---|
| 1, empty | 1.7B | 120 ms | 120 ms | +0.1% |
| 1, filled | 1.7B | 42 ms | 42 ms | +0.3% |
| 16, empty | 1.7B | 1,324 ms | 1,095 ms | -17.3% |
| 16, filled | 1.7B | 317 ms | 308 ms | -2.8% |
| 64, empty | 1.7B | 2,602 ms | 2,790 ms | +7.2% |
| 64, filled | 1.7B | 1,142 ms | 1,152 ms | +0.9% |
| 1, empty | 135M | 30 ms | 30 ms | +0.3% |
| 1, filled | 135M | 20 ms | 21 ms | +4.2% |
| 16, empty | 135M | 243 ms | 202 ms | -16.9% |
| 16, filled | 135M | 80 ms | 84 ms | +6.0% |
| 64, empty | 135M | 503 ms | 529 ms | +5.2% |
| 64, filled | 135M | 267 ms | 289 ms | +8.1% |

With 64 requests and an empty cache, the first token comes 5% to 7% later, because [requests with the same beginning wait](#the-cost-of-waiting) for the first one. With 16 requests it comes earlier for the same reason.

Keep async scheduling on. In an earlier test, NoTattle with `--no-async-scheduling` was 1% to 5% slower than vLLM as it comes with the larger model, and 11% to 33% slower with the small one. Most of that came from the argument, and not from our manager.

## Speed with two GPUs

Two processes, one on each of two Tesla T4, with NIXL in both columns. Each number is the median of three runs.

Tokens per second:

| Requests at once, cache | Model | vLLM with this split | NoTattle | Difference |
|---|---|---|---|---|
| 1, empty | 1.7B | 42 | 42 | +1.1% |
| 1, filled | 1.7B | 49 | 49 | -0.2% |
| 16, empty | 1.7B | 155 | 183 | +18.1% |
| 16, filled | 1.7B | 233 | 232 | -0.4% |
| 64, empty | 1.7B | 202 | 272 | +34.5% |
| 64, filled | 1.7B | 312 | 313 | +0.4% |
| 1, empty | 135M | 178 | 178 | -0.0% |
| 1, filled | 135M | 201 | 191 | -4.9% |
| 16, empty | 135M | 1,061 | 1,186 | +11.7% |
| 16, filled | 135M | 1,584 | 1,493 | -5.8% |
| 64, empty | 135M | 1,696 | 1,921 | +13.3% |
| 64, filled | 135M | 2,198 | 2,053 | -6.6% |

Median time to the first token, with the time that the sender needs:

| Requests at once, cache | Model | vLLM with this split | NoTattle | Difference |
|---|---|---|---|---|
| 1, empty | 1.7B | 586 ms | 565 ms | -3.7% |
| 1, filled | 1.7B | 101 ms | 111 ms | +9.4% |
| 16, empty | 1.7B | 5,600 ms | 3,254 ms | -41.9% |
| 16, filled | 1.7B | 716 ms | 773 ms | +7.9% |
| 64, empty | 1.7B | 19,244 ms | 7,964 ms | -58.6% |
| 64, filled | 1.7B | 1,972 ms | 2,004 ms | +1.6% |
| 1, empty | 135M | 147 ms | 144 ms | -2.0% |
| 1, filled | 135M | 70 ms | 81 ms | +15.4% |
| 16, empty | 135M | 904 ms | 643 ms | -28.9% |
| 16, filled | 135M | 229 ms | 325 ms | +41.6% |
| 64, empty | 135M | 1,813 ms | 1,210 ms | -33.3% |
| 64, filled | 135M | 536 ms | 813 ms | +51.6% |

Our target was a loss of at most 5% in tokens per second. The larger model meets it in every row. The small model misses it in two rows, with 16 and with 64 requests and a filled cache. The loss is before the first token, where the adapter asks the manager several questions about each new request. A larger model needs more time for each step, so there it counts less.

## Speed on a CPU

The difference to vLLM's own manager on GitHub's machines, with five rounds in each run:

| | First run | Second run |
|---|---|---|
| Scheduler time for each step, median | +0.10 ms | +0.03 ms |
| Scheduler time for each step, mean | +0.13 ms | +0.09 ms |
| Scheduler time, slowest 1% from | +1.8 ms | +2.5 ms |
| Tokens per second, empty cache | -1.1% | -0.1% |
| Tokens per second, filled cache | -0.0% | -0.9% |

Our target was at most 1 ms more for each step. The median step meets it, and the slowest 1% do not. Those are the steps in which many requests start at once.

## The cost of waiting

vLLM's own manager lets a request share a block that another request is still filling. Ours lets nobody find a block before it is filled, and [tells the request to wait](vllm.md#requests-that-wait). After a wait, many requests start together, so the adapter gives the next step at most half of the usual tokens.

Both managers reuse the same number of tokens. This is the median time to the first token with an empty cache, in two runs on a CPU:

| | vLLM's own manager | NoTattle |
|---|---|---|
| The first request of each user | 1,315 and 1,853 ms | 486 and 655 ms |
| The requests that wait for it | 1,313 and 1,848 ms | 1,368 and 1,863 ms |

The first requests are faster, because their step has less to read.
