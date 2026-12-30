# NoTattle for vLLM

vLLM saves what the model remembers of a prompt, and reuses it for the next prompt that starts with the same text. With this package, a proved program decides who may reuse what: a user gets only their own saved context, and the public text that you name. You keep `vllm serve`, and you do not need another server, a list of keys or a list of users.

It needs Linux on an x86-64 processor, Python 3.11 or newer, and exactly vLLM 0.36.0. We tested it with Python 3.12 on a CPU, and not on a GPU yet.

## Set it up

1. Make the package. There is no release to download yet, so you need Docker for this one step. It checks the proofs of the program first, and that takes several minutes.

   ```sh
   git clone https://github.com/notattle/notattle
   cd notattle
   docker build --target wheel -t notattle-wheel .
   docker run --rm -v "$PWD/dist":/out notattle-wheel
   ```

   The file in `dist/` works on every computer of the kind above, without Docker, Rattle or Bazel.

2. Make a Python environment.

   ```sh environment
   python3 -m venv ~/notattle-env
   . ~/notattle-env/bin/activate
   ```

   If the computer has no GPU, first install the version of vLLM for a CPU. The second line lets it use 4 GB for saved context, because otherwise it asks for almost all memory:

   ```sh cpu
   pip install "vllm @ https://github.com/vllm-project/vllm/releases/download/v0.36.0/vllm-0.36.0%2Bcpu-cp311-abi3-manylinux_2_39_x86_64.whl" --extra-index-url https://download.pytorch.org/whl/cpu
   export VLLM_CPU_KVCACHE_SPACE=4
   ```

3. Install the package. If vLLM is not there yet, this also installs it.

   ```sh install
   pip install dist/notattle_vllm-*.whl
   ```

4. Write the system prompt that all users share into a file. This example is long, because vLLM only saves whole blocks of tokens (pieces of words). A block has 128 tokens on a CPU.

   ```sh text
   for i in $(seq 1 40); do echo "Rule $i: be polite and give a short answer."; done > system.txt
   ```

5. Start vLLM with two more arguments than usual, the ones on the second line. Those on the third line are only for this trial: they show how much a request reused, and they make an older CPU faster.

   ```sh serve
   NOTATTLE_PUBLIC=system.txt vllm serve HuggingFaceTB/SmolLM2-135M-Instruct \
     --scheduler-cls notattle_vllm.NoTattleScheduler --no-async-scheduling \
     --enable-prompt-tokens-details --dtype float32
   ```

   vLLM prints a line that starts with `NoTattle 0.1.0 is on`. It is ready when it prints `Application startup complete`.

6. Send the user's ID as `cache_salt` in each request. Save this as `check.py`:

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

7. In a second terminal, run it in the same environment and folder: `python check.py`. On a CPU it prints this:

   ```text result
   user-1 reused 0 tokens
   user-1 reused 896 tokens
   user-2 reused 512 tokens
   ```

   The second request of `user-1` reuses almost everything. `user-2` sends the same text, and reuses only the system prompt. On a GPU a block has 16 tokens, so it prints this:

   ```text result-gpu
   user-1 reused 0 tokens
   user-1 reused 912 tokens
   user-2 reused 544 tokens
   ```

## What you have to do

- Your backend has to send the right ID. NoTattle keeps two IDs apart, but it cannot know which person sent a request. Take the ID from the login, and never from a field that the user can fill in.
- Only your backend may reach vLLM. Anybody who can send a request directly can write any ID in it. vLLM's own `--api-key` helps, but it does not tell users apart.
- Use an ID that does not change, such as `user-84213`. vLLM allows at most 128 characters, without `@`, `/` and `\`, so an email address does not work. A new user needs no setup.
- Send the system prompt exactly as it is in the file. A line break at the end of the file does not count. Only an equal start is shared, so everything after the first difference is private to the user. That is slower, but no data leaks.

If a request has no ID, it gets the status 400, and the server goes on. If the proved program stops, vLLM stops too, because it cannot keep users apart without it.

## What is proved, tested and trusted

- Proved: the program `plug` in the package uses our block manager, which decides which request may use which block of memory. It never gives a user a block with another user's private text, for every order of requests, cancels and late messages. Only a start that equals your public text is shared, and no request can change that text. [The claims](proofs.md#the-block-manager) have each rule.
- Tested: the Python adapter between vLLM and the manager, and the step that turns your public text into tokens. If that step gives other tokens than vLLM, nothing is shared from there on.
- Trusted: vLLM itself, the model and the hardware. vLLM is not proved. It has to use only the blocks that it was given, and to say truthfully when a step ended.

Other users can still notice some things from the time that an answer takes. [What is not covered](proofs.md#what-is-not-covered) has the list.

## Limits

The package refuses to start with, or refuses a request that has: a KV connector (transfers between machines), speculative decoding, LoRA, async scheduling, pipeline or data parallelism, cache events, images or other media, prompt embeddings, prompts that come in parts, models with anything but one kind of full attention, and models whose blocks vLLM has to wipe before their use, because the cache has more than one number format.

The public text works for chats with a system prompt. It uses the model's own chat template (the rule that turns messages into one text). If you give vLLM another one with `--chat-template`, or if the request has tools, the tokens can differ early, and then less or nothing is shared.

If `VLLM_PLUGINS` is set, add `notattle` to it. If you run vLLM in Docker, start the container with `--shm-size 2g`, because vLLM needs more shared memory than Docker gives by itself.

## How it works

`plug` runs beside vLLM, and vLLM starts it by itself. The adapter in [`vllm_plugin/src/`](../vllm_plugin/src/notattle_vllm) connects the two. It uses vLLM's own option for a different scheduler, so none of vLLM's files change.

vLLM cannot use a block that our manager did not give it, for two reasons. vLLM's own block pool is never created, so there is no other place to get a block from. And before each step, the adapter compares the blocks that vLLM is about to use with the manager's answers, and stops with an error if they differ.

## Tests with the web server

[`web.py`](../vllm_plugin/web.py) starts a real `vllm serve` with SmolLM2-135M-Instruct on a CPU, and talks to it over HTTP. The system prompt fills 224 tokens in this test.

- Ana sent a chat twice, and reused 0 and then 288 tokens. Ben sent the same chat, and reused only the 224 public tokens.
- Ana and Ben sent the same 16 new texts at the same time, half of them as streams, and 8 other clients left in the middle. Each request reused only the 224 public tokens. When both sent their chats again, each reused 320.
- 1,000 requests with 1,000 new IDs worked without setup, and each reused only the 224 public tokens.
- 20 requests without an ID or with a wrong one, such as an empty one, one with 100,000 characters or a number, all got a status from 400 to 499. The server went on after them.
- Four requests that tried to call their own text public did not change what Ben reused.
- We stopped the manager while the server ran. The next request got the status 500, and vLLM stopped with an error that names the reason.

GitHub also runs the commands of this page on a clean machine.

## Tests of the real memory

[`memory.py`](../vllm_plugin/memory.py) looks at the memory of vLLM's cache itself while vLLM runs. The cache has only 79 blocks for requests in this test, so vLLM has to reuse blocks and to stop and restart some requests. This is the result on a CPU.

- 32 requests ran at once, some with a cancel. In 193 steps, vLLM changed 3,927 blocks. Each of them was a block that the manager gave to a request for the new tokens of that step.
- Nothing changed after the end of a step.
- Before each step of a single request, the test filled every block that the request did not have with NaN ("not a number"). All 11 answers stayed the same, so the model did not read those blocks.

The test also makes a wrong write and a wrong read itself, and notices both.

On a GPU, the end of a step is a harder question, because the GPU works on its own queue. In the source of vLLM 0.36.0, a step ends when an event on the GPU says that the new tokens arrived in normal memory. That event comes after all writes of the step to the cache, as long as async scheduling and speculative decoding are off. The package refuses both.

## Compared with vLLM's own manager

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
