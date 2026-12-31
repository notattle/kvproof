# NoTattle for vLLM

vLLM saves what the model remembers of a prompt, and reuses it for the next prompt that starts with the same text. With this package, a proved program decides who may reuse what: a user gets only their own saved context, and the public text that you name. You keep `vllm serve`, and you do not need another server, a list of keys or a list of users.

It needs Linux on an x86-64 processor, Python 3.11 or newer, and exactly vLLM 0.36.0. We tested it on CPUs and on NVIDIA Tesla T4s, [a small GPU](#tests-on-a-gpu). On a GPU, vLLM 0.36.0 needs a driver for CUDA 13. Each version of the package works with one version of vLLM, and refuses to start with another one. [The changes](../CHANGELOG.md) say which.

## Set it up

1. Make a Python environment.

   ```sh environment
   python3 -m venv ~/notattle-env
   . ~/notattle-env/bin/activate
   ```

   If the computer has no GPU, first install the version of vLLM for a CPU. The second line lets it use 4 GB for saved context, because otherwise it asks for almost all memory:

   ```sh cpu
   pip install "vllm @ https://github.com/vllm-project/vllm/releases/download/v0.36.0/vllm-0.36.0%2Bcpu-cp311-abi3-manylinux_2_39_x86_64.whl" --extra-index-url https://download.pytorch.org/whl/cpu
   export VLLM_CPU_KVCACHE_SPACE=4
   ```

2. Install the package. If vLLM is not there yet, this also installs it.

   ```sh install
   pip install notattle-vllm
   ```

3. Write the system prompt that all users share into a file. This example is long, because vLLM only saves whole blocks of tokens (pieces of words). A block usually has 128 tokens on a CPU and 64 on a GPU.

   ```sh text
   for i in $(seq 1 40); do echo "Rule $i: be polite and give a short answer."; done > system.txt
   ```

4. Start vLLM with one more argument than usual, the one on the second line. Those on the third line are only for this trial: they show how much a request reused, and they make an older CPU faster.

   ```sh serve
   NOTATTLE_PUBLIC=system.txt vllm serve HuggingFaceTB/SmolLM2-135M-Instruct \
     --scheduler-cls notattle_vllm.NoTattleScheduler \
     --enable-prompt-tokens-details --dtype float32
   ```

   vLLM prints a line that starts with `NoTattle 0.1.0 is on`. It is ready when it prints `Application startup complete`.

5. Send the user's ID as `cache_salt` in each request. Save this as `check.py`:

   ```python check
   from openai import OpenAI

   client = OpenAI(base_url="http://localhost:8000/v1", api_key="none")
   system = open("system.txt").read().removesuffix("\n")
   secret = "My address is 12 Example Street. " * 40

   for user in ("user-1", "user-1", "user-2"):
       answer = client.chat.completions.create(
           model="HuggingFaceTB/SmolLM2-135M-Instruct",
           messages=[{"role": "system", "content": system}, {"role": "user", "content": secret}],
           max_tokens=8,
           extra_body={"cache_salt": user},
       )
       print(user, "reused", answer.usage.prompt_tokens_details.cached_tokens, "tokens")
   ```

6. In a second terminal, run it in the same environment and folder: `python check.py`. It prints this:

   ```text result
   user-1 reused 0 tokens
   user-1 reused 896 tokens
   user-2 reused 512 tokens
   ```

   The second request of `user-1` reuses almost everything. `user-2` sends the same text, and reuses only the system prompt. The numbers are the same with blocks of 64 tokens. With another block size they can differ.

### Check the file

You do not have to trust our upload. The same source always gives the same file, so you can make it yourself and compare. For this you need Docker. It checks the proofs of the program first, and that takes several minutes. Use the tag of your version:

```sh
git clone --branch v0.1.0 https://github.com/notattle/notattle
cd notattle
docker build --target wheel -t notattle-wheel .
docker run --rm -v "$PWD/dist":/out notattle-wheel
pip download --no-deps --dest downloaded notattle-vllm==0.1.0
sha256sum dist/*.whl downloaded/*.whl
```

Both files must have the same checksum. The page of the file on [PyPI](https://pypi.org/project/notattle-vllm/) also names the commit and the GitHub workflow that uploaded it. No person uploads files by hand.

## What you have to do

- Your backend has to send the right ID. NoTattle keeps two IDs apart, but it cannot know which person sent a request. Take the ID from the login, and never from a field that the user can fill in.
- Only your backend may reach vLLM. Anybody who can send a request directly can write any ID in it. vLLM's own `--api-key` helps, but it does not tell users apart.
- Use an ID that does not change, such as `user-84213`. vLLM allows at most 128 characters, without `@`, `/` and `\`, so an email address does not work. A new user needs no setup.
- Send the system prompt exactly as it is in the file. A line break at the end of the file does not count. Only an equal start is shared, so everything after the first difference is private to the user. That is slower, but no data leaks.

If a request has no ID, it gets the status 400, and the server goes on. If the proved program stops, vLLM stops too, because it cannot keep users apart without it.

## Two vLLM processes that share the work

Two vLLM processes can share the work: one reads the prompts (the sender), and the other one gets the saved context and writes the answers (the receiver). vLLM calls this disaggregated prefilling. NoTattle supports one way to do it: vLLM's NIXL connector, in which the receiver reads the sender's memory. NIXL is a program that copies memory between processes and machines.

Install NIXL 1.5.2 from the folder of the repository. The file has the checksums:

```sh nixl
pip install --no-deps --require-hashes -r vllm_plugin/nixl.txt
```

Start both. Here they run on one computer, with one GPU or one processor core each:

```sh pair
start() { # PLACE PORT ROLE
  CUDA_VISIBLE_DEVICES=$1 VLLM_CPU_OMP_THREADS_BIND=$1 VLLM_NIXL_SIDE_CHANNEL_PORT=560$1 NOTATTLE_PUBLIC=system.txt \
    vllm serve HuggingFaceTB/SmolLM2-135M-Instruct --port $2 \
    --scheduler-cls notattle_vllm.NoTattleScheduler --dtype float32 \
    --kv-transfer-config '{"kv_connector": "NixlConnector", "kv_role": "'$3'", "kv_load_failure_policy": "recompute"}'
}
start 0 8100 kv_producer &
start 1 8200 kv_consumer &
wait
```

Your backend asks the sender first, for one token. The answer has the field `kv_transfer_params`, which is a message for the receiver. The backend gives it to the receiver together with the same request. Save this as `pair.py`:

```python pair-check
from urllib.request import urlopen
from openai import OpenAI

sender = OpenAI(base_url="http://localhost:8100/v1", api_key="none")
receiver = OpenAI(base_url="http://localhost:8200/v1", api_key="none")
ask = {"do_remote_decode": True, "do_remote_prefill": False}

def chat(server, user, message, length):
    return server.chat.completions.create(
        model="HuggingFaceTB/SmolLM2-135M-Instruct",
        messages=[{"role": "user", "content": "My address is 12 Example Street. " * 40}],
        max_tokens=length,
        temperature=0,
        extra_body={"cache_salt": user, "kv_transfer_params": message},
    )

def received():
    lines = urlopen("http://localhost:8200/metrics").read().decode().splitlines()
    return sum(float(line.split()[-1]) for line in lines if line.startswith("vllm:external_prefix_cache_hits_total"))

for user, of in (("user-1", "user-1"), ("user-2", "user-1")):
    before = received()
    message = chat(sender, of, ask, 1).kv_transfer_params
    chat(receiver, user, message, 8)
    print(user, "with the message for", of, "received", int(received() - before), "tokens")
```

It prints this:

```text pair-result
user-1 with the message for user-1 received 391 tokens
user-2 with the message for user-1 received 0 tokens
```

The second request is a mistake of the backend. The receiver does not use the message, and reads the prompt itself. So the answer is right, but slower.

What you have to do for this:

- Give the message to the receiver unchanged, and only to one receiver. The receiver uses each message once. It cannot know what another receiver did with it.
- Delete `kv_transfer_params` from what your users send. Whoever can write this field can name any block of the sender.
- Let only the two processes reach the ports of each other. NIXL gives everybody who can reach them the cache memory.
- The message has the prompt in it, as tokens. So treat it like the prompt, and expect it to be larger than without NoTattle.
- Set the same `kv_lease_duration` on both sides if you change it. After this time (30 seconds, and longer while the receiver gives signs of life) the sender frees the blocks. [What we have to trust then](proofs.md#what-we-trust) is on the page with the claims.

The package refuses the push mode, other connectors, `kv_both`, transfers back to the sender, checksums of vLLM for the transfer, and more than one GPU for each process.

On a GPU, it also refuses transfers through normal memory (`"kv_buffer_device": "cpu"`), because vLLM 0.36.0 gave wrong answers with them in [our test](#two-processes-on-two-gpus). By default, vLLM sends from GPU to GPU.

## What is proved, tested and trusted

- Proved: the program `plug` in the package uses our block manager, which decides which request may use which block of memory. It never gives a user a block with another user's private text, for every order of requests, cancels and late messages. Only a start that equals your public text is shared, and no request can change that text. [The claims](proofs.md#the-block-manager) have each rule.
- Tested: the Python adapter between vLLM and the manager, and the step that turns your public text into tokens. If that step gives other tokens than vLLM, nothing is shared from there on.
- Trusted: vLLM itself, the model and the hardware. vLLM is not proved. It has to use only the blocks that it was given, and to say truthfully when a step ended.

Other users can still notice [some things from the time](#what-the-time-of-an-answer-tells) that an answer takes. [What is not covered](proofs.md#what-is-not-covered) has more limits.

## Limits

The package refuses to start with, or refuses a request that has: a KV connector other than [this one](#two-vllm-processes-that-share-the-work), speculative decoding, LoRA, more than two steps at once (`--async-scheduling-depth`), pipeline or data parallelism, cache events, images or other media, prompt embeddings, prompts that come in parts, models with anything but one kind of full attention, and models whose blocks vLLM has to wipe before their use, because the cache has more than one number format.

The public text works for chats with a system prompt. It uses the model's own chat template (the rule that turns messages into one text). If you give vLLM another one with `--chat-template`, or if the request has tools, the tokens can differ early, and then less or nothing is shared.

If `VLLM_PLUGINS` is set, add `notattle` to it. If you run vLLM in Docker, start the container with `--shm-size 2g`, because vLLM needs more shared memory than Docker gives by itself.

## How it works

`plug` runs beside vLLM, and vLLM starts it by itself. The adapter in [`vllm_plugin/src/`](../vllm_plugin/src/notattle_vllm) connects the two. It uses vLLM's own option for a different scheduler, so none of vLLM's files change.

vLLM cannot use a block that our manager did not give it, for two reasons. vLLM's own block pool is never created, so there is no other place to get a block from. And before each step, the adapter compares the blocks that vLLM is about to use with the manager's answers, and stops with an error if they differ.

## Two steps at once

By default, vLLM plans the next step while the GPU still computes the last one. vLLM calls this async scheduling. So one request can have two steps at once, and vLLM plans the second one before it knows the tokens of the first one. `--no-async-scheduling` turns that off, and NoTattle works with both.

The proved manager did not have to change for this. These rules of [the claims](proofs.md#the-block-manager) cover it for any number of steps:

- A block stays reserved until every step that uses it ended, also if its request stopped or was cancelled before.
- A block can be found only after the step that completes it ended well, the steps before it ended, and all its tokens are known.
- A message about a step of a request that stopped changes nothing for a later request.

The adapter has to do its part, and that is only tested: it reports each step when it really ended, in the right order, and it gives the manager the tokens of a step before it reports the end of the step. It also lets vLLM wait for one step before vLLM stops a running request to get its blocks, because the manager does not give them away earlier.

## Tests with the web server

[`web.py`](../vllm_plugin/web.py) starts a real `vllm serve` with SmolLM2-135M-Instruct on a CPU, and talks to it over HTTP. The system prompt fills 224 tokens in this test.

- Ana sent a chat twice, and reused 0 and then 288 tokens. Ben sent the same chat, and reused only the 224 public tokens.
- Ana and Ben sent the same 16 new texts at the same time, half of them as streams, and 8 other clients left in the middle. Each request reused only the 224 public tokens. When both sent their chats again, each reused 320.
- 1,000 requests with 1,000 new IDs worked without setup, and each reused only the 224 public tokens.
- 20 requests without an ID or with a wrong one, such as an empty one, one with 100,000 characters or a number, all got a status from 400 to 499. The server went on after them.
- Four requests that tried to call their own text public did not change what Ben reused.
- We stopped the manager while the server ran. The next request got the status 500, and vLLM stopped with an error that names the reason.

GitHub also runs the commands of this page on a clean machine.

## What the time of an answer tells

A saved context makes an answer faster, so time can tell a secret. [`timing.py`](../vllm_plugin/timing.py) starts a real `vllm serve` and lets Ben guess. Before each try, a coin decides whether the thing is true. Ben then sends one request and sees only how long it takes. He first gets 200 tries with the answer, to learn what fast and slow mean, and then he guesses 200 others. If he is right half of the time, he learns nothing.

This is how often he was right on a CPU, with SmolLM2-135M-Instruct. Each setting ran on its own machine. The range is where the true number lies in 95 of 100 such tests:

| What Ben tries to find out | vLLM without the user's ID | vLLM with the ID | NoTattle |
|---|---|---|---|
| Did Ana send this private text before? | 100% (97% to 100%) | 44% (37% to 50%) | 46% (39% to 52%) |
| Does Ana send this private text now? | 98% (95% to 99%) | 52% (45% to 58%) | 51% (44% to 58%) |
| Is this start of a text public? | 100% (98% to 100%) | 46% (40% to 53%) | 90% (84% to 93%) |
| Is somebody else busy? | 100% (97% to 100%) | 100% (98% to 100%) | 97% (94% to 99%) |

This is the same test on one NVIDIA Tesla T4, with SmolLM2-1.7B-Instruct and longer texts:

| What Ben tries to find out | vLLM without the user's ID | vLLM with the ID | NoTattle |
|---|---|---|---|
| Did Ana send this private text before? | 100% (98% to 100%) | 52% (45% to 59%) | 48% (41% to 55%) |
| Does Ana send this private text now? | 98% (96% to 99%) | 52% (46% to 59%) | 52% (45% to 59%) |
| Is this start of a text public? | 98% (96% to 99%) | 46% (39% to 53%) | 98% (95% to 99%) |
| Is somebody else busy? | 99% (96% to 100%) | 100% (98% to 100%) | 100% (98% to 100%) |

vLLM hides Ana's text in this test as well as NoTattle does, if each request has the user's ID. The difference is the proof about the blocks, and that NoTattle refuses a request without an ID. vLLM with the ID shares no text between users, so there is nothing public to find.

In this test, Ben could not find out what Ana wrote. But two things stay visible with NoTattle. Ben can find out whether a text is public, because all users share it. And he can notice that the machine is busy. If a system prompt has to stay secret, do not name it as public text.

To see whether the test finds a leak at all, we made a mistake in the adapter on purpose: it gave all requests the same user. On the CPU, Ben then guessed 100 of 100 right for Ana's earlier text, and 98 of 100 while her request still ran. On the GPU, he guessed 200 of 200 right for both.

The test has limits. Ben sends one request for each guess, over a connection on the same machine, and Ana sends at most one. With many more tries, a smaller difference can become visible. GitHub runs a short version of this test for each change.

## Tests of the real memory

[`memory.py`](../vllm_plugin/memory.py) looks at the memory of vLLM's cache itself while vLLM runs. The cache has only 79 blocks for requests in this test, so vLLM has to reuse blocks and to stop and restart some requests. This is the result on a CPU, and [a GPU](#tests-on-a-gpu) gave the same picture.

- 32 requests ran at once, some with a cancel. In 201 steps, vLLM changed 3,865 blocks, and in 198 of those steps a request had two steps at once. Each block was one that the manager gave to a request for the new tokens of a running step.
- Nothing changed after the end of a step, and no block went to a new use while a running step still used it.
- Before each step of a single request, the test filled every block that the request did not have with NaN ("not a number"). All 11 answers stayed the same, so the model did not read those blocks.

The test also makes three mistakes itself, and notices all of them: a wrong write, a wrong read, and an adapter that reports running steps as ended when their request stops. With `--no-async-scheduling`, the test passes too.

vLLM turns async scheduling off on a CPU. [`overlap.py`](../vllm_plugin/overlap.py) turns it on again for these tests, so they do not need a GPU to have two steps at once.

On a GPU, the end of a step is a harder question, because the GPU works on its own queue. In the source of vLLM 0.36.0, a step ends when an event on the GPU says that the new tokens arrived in normal memory. That event comes after all writes of the step to the cache, as long as speculative decoding is off, which the package refuses. With two steps at once, the next step can already write at that moment, but only to blocks that the manager keeps reserved for it.

## Tests of two processes

[`pair.py`](../vllm_plugin/pair.py) starts two real `vllm serve` on a CPU that share the work, first as they come and then with NoTattle. The test is also the backend, so it can make mistakes with the messages. This is what happened with NoTattle:

- Ana and Ben sent 24 requests at once, 16 of them with the same 8 texts. All answers were the same as with plain vLLM, and 7,872 tokens came from the sender.
- We gave requests the message of another user, or of another text of the same user. All 4 read their prompt again and gave the right answer. The right request could still use its message after that.
- We gave a message to the receiver a second time. It read the prompt again.
- 12 wrong messages, such as one with a token less, all got the status 400.
- We cancelled 4 requests each before, during and after their transfer. All blocks became free again, and nobody found a block of a transfer that did not end.
- A transfer failed, and another one took longer than the lease. With `"kv_load_failure_policy": "recompute"` the receiver read the prompt again and gave the right answer. With `"fail"`, the status was 500.
- We killed the receiver during a transfer, and the sender before one and during another one. The other side went on and gave the right answers.

Plain vLLM trusts the backend here, so we made the same two mistakes with it. With the message of Ana's request, Ben's answer had words of Ana's text, and his next request without a message was wrong too. With a message that came a second time, after the sender gave the blocks to Ben, Ana's answer had words of Ben's text. vLLM refuses a message whose lease ran out, so for this second test we made the lease longer, 200 seconds instead of 30. These are mistakes of the backend that we made on purpose, so they do not show that a normal setup leaks.

[`pair_memory.py`](../vllm_plugin/pair_memory.py) looks at the real memory of both processes. In 24 transfers, 4 of them with a cancel, no block changed that a running step or transfer did not own, and the sender's blocks stayed as they were until the transfer ended. Each block that arrived was the same as the sender's. The test makes three wrong writes and three mistakes in the adapter, and notices all of them.

## Two processes on two GPUs

We ran the tests of the section before this one on a machine with two NVIDIA Tesla T4, one for each process, on 2026-12-31. NIXL sent the blocks from GPU to GPU. The results were the same as on a CPU:

- All 24 answers of Ana and Ben were the same as with plain vLLM, and 7,872 tokens came from the sender. The wrong messages, the cancels, the failures, the transfer that takes too long and the two deaths ended as in the list above.
- Real memory: the sender sent 240 blocks, and 177 of them arrived. On both sides, no block changed that a running step or transfer did not own. In 24 of 24 transfers, the receiver got exactly what the sender had. The 20 answers that were not cancelled were the same as without a transfer. The same test also passed with `--no-async-scheduling`.

We also tested plain vLLM with transfers through normal memory. We let it read prompts in parts of 100 tokens, so that a part ends in the middle of a block of 32. After requests of Ana, 6 of 12 of Ben's answers were wrong. None had words of Ana. With parts of 96 tokens, which end with a block, all 12 were right, and so they were from GPU to GPU. We think that vLLM does not copy the rest of a block that was only partly filled, so the receiver gets what was there before. That could be another user's context, so NoTattle refuses this setting.

## Tests on a GPU

We ran the commands of this page and the tests of the sections around this one on one NVIDIA Tesla T4 with 16 GB, with driver 580.178.04 and vLLM 0.36.0 from PyPI, on 2026-12-30. The model was SmolLM2-135M-Instruct with 32-bit numbers. All of them passed.

- The commands of this page gave the result that the page shows.
- Real memory: 201 steps changed 3,914 blocks, and all of them were blocks for the new tokens of a running step. In 198 steps, a request had two steps at once. Nothing changed after the end of a step. The test read the memory through a second queue of the GPU, which does not wait for the first one, and it noticed a late write that we made on purpose. With all blocks of others hidden, 11 of 11 answers stayed the same. The same test also passed with `--no-async-scheduling`.
- Web server: the same results as on a CPU, also for 1,000 new IDs.
- Same answers: all 100 whole answers had the same tokens as with vLLM's own manager, also with cancels. On a GPU, vLLM can give another answer to the same request when other requests run beside it. In this test it did not: 28 requests with a filled and with an empty cache gave the same tokens.

These are tests of one model on one kind of GPU, and no proof. The GPU and vLLM stay trusted. [How to run them](development.md#test-on-a-gpu) is in the development guide.

## Compared with vLLM's own manager

We ran vLLM 0.36.0 on a CPU with SmolLM2-135M-Instruct, once with vLLM's own block manager and once with ours. Both had two steps at once. The cancels gave the same results with `--no-async-scheduling`.

- 32 requests of four users ran at once, at temperature 0. In 10 rounds, all answers had the same tokens with both managers.
- First, only Ana's 8 requests ran. Then all 32 ran, and we cancelled 8 of them, each while the model was computing. The other 24 answers had the same tokens with both managers. Ben sends the same beginning as Ana. Ana's requests reused 96 or 128 tokens each. Ben's first request reused 0, and his later ones waited for it and reused its blocks.
- We cancelled the first request of each user in its first step, while others waited for it. The other 28 requests all finished, with the same tokens as with vLLM's own manager.
- We sent 8 requests with a beginning of 900 tokens, and vLLM read at most 128 tokens of a request in each step. The later requests of each user waited over several steps, and then reused 896 tokens.
- A separate record in the test noted who wrote each block last. Each reused block was written for the same user, no block of a running step was given away, and at the end all blocks were free again.

## Speed on a GPU

We compared vLLM as it comes with NoTattle, using [`speed.py`](../vllm_plugin/speed.py) on one Tesla T4, on a machine with 4 processor cores. Both had async scheduling on, which is how vLLM starts by default. Each request has 500 tokens and gets an answer of 128 tokens, and requests of the same user share 400 tokens. Each number is the median of three runs, with five rounds each for the small model and two for the larger one. Both models use 16-bit numbers.

This is the number of tokens per second:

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

The models are SmolLM2-1.7B-Instruct and SmolLM2-135M-Instruct. The second one is very small, so the GPU needs little time for each step, and the work of a block manager counts more.

Keep async scheduling on. In an earlier test on the same kind of GPU, NoTattle with `--no-async-scheduling` was 1% to 5% slower than vLLM as it comes with the larger model, and 11% to 33% slower with the small one. Most of that came from the argument, and not from our manager.

This is the median time to the first token:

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

With 64 requests and an empty cache, the first token still comes 5% to 7% later, because [requests with the same beginning wait](#requests-that-wait) for the first one. With 16 requests it comes earlier for the same reason: the first step has less to read. Both reused the same number of tokens in every row.

## Speed with two GPUs

This is the same comparison with two processes, one on each of two Tesla T4, on a machine with 4 processor cores. Both columns use NIXL and the same split. This is the number of tokens per second, as the median of three runs:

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

Our target was a loss of at most 5%. The larger model meets it in every row. The small model misses it in two rows, with 16 and with 64 requests and a filled cache.

This is the median time to the first token. It includes the time that the sender needs:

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

The loss of the small model is at the start. In a separate measurement with 64 requests, the first token came about a quarter of a second later, and after it both were equally fast. For each new request, the adapter has to ask the manager several questions over a pipe, and give it the tokens of the message. The two engines, the two web servers and the test share 4 processor cores for this. A larger model needs more time for each step, so there it counts less.

With an empty cache, NoTattle was faster. We did not look for the cause. [Requests with the same beginning wait](#requests-that-wait) for the first one, so the order of the work is different.

## Speed on a CPU

We ran the speed comparison twice on GitHub's machines, with five rounds each. This is the difference to vLLM's own manager:

| | First run | Second run |
|---|---|---|
| Scheduler time for each step, median | +0.10 ms | +0.03 ms |
| Scheduler time for each step, mean | +0.13 ms | +0.09 ms |
| Scheduler time, slowest 1% from | +1.8 ms | +2.5 ms |
| Tokens per second, empty cache | -1.1% | -0.1% |
| Tokens per second, filled cache | -0.0% | -0.9% |

So the speeds are about the same. Our target was at most 1 ms more for each step. The median step meets it, and the slowest 1% do not. Those are the steps in which many requests start at once, because the adapter asks the manager about each one over a pipe. The scheduler time is all the time that vLLM's scheduler takes for a step, with every question to a block manager.

## Requests that wait

When the 32 requests arrive together and the cache is empty, vLLM's own manager lets a request share a block that another request is still filling. Our manager lets nobody find a block before it is filled. Instead, it tells a request to wait if a running request of the same user, or one with a public block there, will fill the next block of its text. vLLM then asks again at the next step. When the wait ends, all these requests start together. In one large step, each of them would get its first token only at the end of that step. So after a step in which a request had to wait, the adapter gives the next step at most half of the usual tokens. On [the GPU](#speed-on-a-gpu), with 64 requests and an empty cache, the first token came 17% and 31% later in an earlier test without this rule and without async scheduling. It now comes 7% and 5% later. We calculated the cause from the number of tokens in each step, and we did not measure the effect of this rule alone.

Both managers reuse 2,688 prompt tokens in this round, and 3,328 in the next one. Before we added the wait, ours reused 0 in the first round, and vLLM was 7% to 37% slower with it.

This is the median time to the first token with an empty cache, in the two runs on a CPU:

| | vLLM's own manager | NoTattle |
|---|---|---|
| The first request of each user | 1,315 and 1,853 ms | 486 and 655 ms |
| The requests that wait for it | 1,313 and 1,848 ms | 1,368 and 1,863 ms |

The first requests are faster, because their step has less to read. The requests that wait were 55 and 15 ms slower. The first run was before the change to the step after a wait.

## The users in this test

vLLM's own manager also kept Ana and Ben apart in this test, because both managers get the user from `cache_salt`. The difference is that ours has a proof for its part.
