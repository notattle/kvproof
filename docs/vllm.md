# NoTattle for vLLM

This page shows how to run NoTattle with `vllm serve`, what your backend has to do, and what does not work. [Tests and speed](results.md) are on their own page.

You need:

- Linux on an x86-64 processor, and Python 3.11 or newer
- exactly vLLM 0.36.0. Each version of the package works with one version of vLLM, and [the changes](../CHANGELOG.md) say which.
- an NVIDIA GPU with a driver for CUDA 13, or a CPU. We tested only the [Tesla T4](results.md#on-a-gpu), a small GPU.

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

   vLLM prints a line that starts with `NoTattle 0.1.3 is on`. It is ready when it prints `Application startup complete`. On a CPU, the first start can take several minutes.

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
git clone --branch v0.1.3 https://github.com/notattle/notattle
cd notattle
docker build --target wheel -t notattle-wheel .
docker run --rm -v "$PWD/dist":/out notattle-wheel
pip download --no-deps --dest downloaded notattle-vllm==0.1.3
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

- Give the message to the receiver unchanged, and only to one receiver. If two get it, at most one of them can use it, because the sender says yes only once. The other one reads the prompt itself, which is right but slower.
- Ask the sender again if you ask for a new answer, for example after an error. With `n` above 1, each answer starts a copy, and only one of them gets the sender's yes. The others read the prompt again, or reuse what the receiver saved by then.
- Delete `kv_transfer_params` from what your users send. Whoever can write this field can name any block of the sender.
- Let only the two processes reach the ports of each other. NIXL gives everybody who can reach them the cache memory.
- The message has the prompt in it, as tokens. So treat it like the prompt, and expect it to be larger than without NoTattle.
- Use the same version of NoTattle on both sides. The receiver refuses a message without the name and the number that this version adds.
- Set the same `kv_lease_duration` on both sides if you change it. After this time (30 seconds, and longer while the receiver gives signs of life) the sender frees the blocks. If the receiver still copies then, the sender says no to it, and the receiver reads the prompt itself.

The package refuses the push mode, other connectors, `kv_both`, transfers back to the sender, checksums of vLLM for the transfer, and more than one GPU for each process.

On a GPU, it also refuses transfers through normal memory (`"kv_buffer_device": "cpu"`), because vLLM 0.36.0 gave wrong answers with them in [our test](results.md#two-processes). By default, vLLM sends from GPU to GPU.

## What is proved, tested and trusted

| | What it is |
|---|---|
| Proved in Rattle | The block manager, which decides which request may use which block of memory. [The claims](proofs.md) have each rule. |
| Tested | The Python adapter between vLLM and the manager, the pipe between them, and the step that turns your public text into tokens |
| Trusted | vLLM itself, the model and the hardware. vLLM has to use only the blocks that it was given, and to say truthfully when a step ended. |

Other users can still notice [some things from the time](results.md#what-the-time-of-an-answer-tells) that an answer takes: which text is public, and that the machine is busy.

## Limits

vLLM does not start, or a request gets an error, with any of these:

- a model with anything but one kind of full attention, or one whose blocks vLLM has to wipe before their use
- speculative decoding, LoRA, pipeline or data parallelism, or `--async-scheduling-depth` above two
- images and other media, prompt embeddings, or prompts that come in parts
- cache events, or a KV connector other than [NIXL as described here](#two-vllm-processes-that-share-the-work)

Public text works for chats with a system prompt and the model's own chat template (the rule that turns messages into one text). With `--chat-template`, or with tools in the request, less or nothing of it may be shared.

If `VLLM_PLUGINS` is set, add `notattle` to it. In Docker, start the container with `--shm-size 2g`, because vLLM needs more shared memory than Docker gives by itself.

## How it works

```text
your backend ── cache_salt ──> vllm serve ──> adapter (Python) ──> plug (Rattle, proved block manager)
                                    │                                   │
                                    └── uses only the blocks <──────────┘ block numbers
```

vLLM starts `plug` by itself. The adapter in [`vllm_plugin/src/`](../vllm_plugin/src/notattle_vllm) uses vLLM's own option for another scheduler, so none of vLLM's files change.

vLLM's own block pool is never created, so there is no other place to get a block from. Before each step, the adapter also compares the blocks that vLLM is about to use with the manager's answers, and stops with an error if they differ.

### Two steps at once

By default, vLLM plans the next step while the GPU still computes the last one ("async scheduling"). NoTattle works with it, and also with `--no-async-scheduling`. The proofs cover any number of steps at once:

- A block stays reserved until every step that uses it ended, also if its request was cancelled.
- A block can be found only after the step that completes it ended well.
- A late message about a stopped request changes nothing.

The adapter has to report each step in the right order, and only when it really ended. That is only tested.

### Requests that wait

If two requests of the same user start with the same text, the second one waits until the first one filled the block, and then reuses it. A request never waits because of another user's private text. Without a wait, both would compute the same text. [The effect on speed](results.md#the-cost-of-waiting) is on the page with the results.
