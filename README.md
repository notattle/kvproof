# NoTattle

NoTattle is an LLM engine that is built so that it cannot mix up its users' data. Other engines test for that. NoTattle proves it, and a change that breaks one of the proved rules does not build.

An LLM engine saves what the model remembers of a prompt, so that the model does not have to read the same text twice. This saved context is called the KV cache. If the engine gives it to the wrong request, one user can see another user's data. In NoTattle, a computer checked a proof that a request only gets context from its own user or from public entries, and that its answer is made only from that request.

NoTattle is a research project at checkpoint 4, and not a replacement for a production engine. It runs SmolLM2-135M-Instruct, a small chat model, on a CPU, and it answers one request at a time at about 8 tokens per second. The proof covers the cache, the engine and the core of the server. The model's math and the network loop are only tested. "What is only tested", "What we trust" and "What is not covered" have the full list.

The code and its proofs are written in [Rattle](https://github.com/anthropics/rattle), a language like Rust that refuses to build a program until its promises are proved. The cache is a package of its own with the name `kvproof`, which is also the name of this repository.

## Why this matters

Serving engines reuse memory between users for speed, and a bug there can show one user's data to another. These bugs are hard to notice, because they usually cause no error. A [paper from December 2026](https://arxiv.org/abs/2611.06138) studied 67 bugs in how vLLM, SGLang and TensorRT-LLM manage this memory, and 59 of them raised no error. Two public cases:

- In October 2026, [Cloudflare reported](https://blog.cloudflare.com/kv-cache-exposure-remediation/) that 155 responses of a model that it hosts were affected by a bug that put data from other customers' requests into answers. The prompts were too long for the cache. The engine, SGLang, marked them as rejected but still processed them, and wrote answers from old cache memory that earlier requests had left.
- In 2025, a [security advisory for vLLM](https://github.com/advisories/GHSA-rm76-4mrf-v9r8) said that two different prompts could share a hash, so that a request could reuse a context made from other text. The advisory describes the risk and reports no actual leak. It was rated low severity and is fixed.

Our rules "exact data", "scrubbing" and "clean start" are about leftover memory, and "exact match" is about shared hashes. We prove them for one program on one CPU. Cloudflare's bug was in the transfer of a context between two GPU machines, and nothing here covers that.

An operator with many customers has three usual choices. They can share one engine and rely on its tests, turn off the reuse of context and pay for the extra work, or run a separate engine for each customer. NoTattle works toward a fourth choice, which is to share the engine and have a proof that the customers stay apart.

## How it keeps users apart

Each row is a way in which data can reach the wrong user, and what the code does about it. The build proves every row for all inputs, and not only for the ones that somebody thought of testing.

| What can go wrong | What NoTattle does | Rule |
|---|---|---|
| A request runs as the wrong user | The user comes only from the key in this request, and the whole key has to match. The server keeps no user from an earlier request. | Right user |
| A user finds another user's context | Each saved context has an owner. A lookup compares the owner. | Isolation |
| Two different texts are taken for the same one | A lookup compares every token of the text, and not a hash (a short number computed from it). | Exact match |
| Two saved contexts end up in the same memory | A block of memory never belongs to more than one entry. | No sharing |
| Bytes of an earlier user are left in memory | A deleted block is overwritten with zeros before it is used again. The working memory holds exactly the loaded context and nothing older. | Scrubbing, Exact data, Clean start |
| A prompt is too long, and the engine answers anyway | The server refuses the prompt. It never cuts it, and the model does not run. | Clear refusals, Right answer |
| A response has parts of another response | The response is made only from this request and from what the engine wrote for it. | Right answer |
| A user makes a context public | No request can do that. Only the operator can, when the server starts. | No public saves |
| The reuse count tells a user what others wrote | How much is reused depends only on the prompt and on entries that this user may read. | No influence |

This works in three steps:

1. Each rule is written next to the function that has to keep it, as a promise about every possible input.
2. The build checks a proof of each promise. The checker does not run examples. It follows the logic of the code.
3. If a proof does not fit the code, there is no program. So a later change to the code cannot break a proved rule by accident. Somebody would have to change the rule itself, and that is visible in the source.

To see whether this works, we planted 20 bugs, most of them of these kinds. The build refused all 20. The ordinary tests missed one, which was the bug that compares hashes.

The proof covers the decisions of our program on one CPU. It does not make the hardware, the operating system or the proof checker correct, and a promise is only as good as its wording. "What is proved" has the exact rules.

## What is in this repository

There are four crates (packages of code) with the parts, and small programs that use them:

| Crate | What it does | What the build proves |
|---|---|---|
| `kvproof`, in `src/` | The cache | Every contract below |
| `engine` | Finds saved context for a prompt, has the model read the rest, and saves the result | Every contract below |
| `server` | Turns the bytes of a request into the bytes of a response: it finds the user, reads the request, and has the engine answer it | Every contract below |
| `model` | A Llama model and its tokenizer, which turns text into numbers called tokens | Only that it is memory safe |

## How to start the server

First build it, as in "How to rebuild". The program is then `bazel-bin/serve/serve` in the build container, and it runs on Linux with an x86-64 processor. It needs a folder with the files `model.safetensors`, `tokenizer.json` and `config.json` of the model. `modal_build.py` has their addresses and checksums.

The key file has one line for each key: a user number, a space, and a key of at least 16 characters. These two keys are fake:

```
1 fake-key-for-ana-0001
2 fake-key-for-ben-0002
```

```sh
bazel-bin/serve/serve MODEL_FOLDER KEY_FILE
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer fake-key-for-ana-0001" \
  -d '{"messages":[{"role":"user","content":"What is the capital of France?"}],"temperature":0}'
```

The server listens on `127.0.0.1:8000`, so only programs on the same machine can reach it. `--address ADDRESS` changes that. The server has no encryption. If other machines have to reach it, put it behind a proxy that has encryption, because otherwise anybody on the network can read the keys and the chats.

With `--share-system-text`, the operator saves the context of the model's usual system text as public before the first request. Every user can then reuse it. No request can save a public context.

| Request | Answer |
|---|---|
| `POST /v1/chat/completions` | The model's answer, in the format of the OpenAI chat API. With `"stream": true` it comes in parts. |
| `GET /v1/models` | The name of the one model |
| `GET /health` | `{"status":"ok"}` |

The body can have `messages`, `max_tokens`, `temperature`, `top_p`, `seed`, `stream`, `model` and `user`. Any other field gets an error, and so does a field that is there twice.

- A message has a `role` (`system`, `user` or `assistant`) and a `content`, which is text.
- `temperature` is from 0 to 2, and 1 if it is not there. `top_p` is above 0 and at most 1, and 1 if it is not there. The server ignores digits after the third decimal.
- `seed` is 0 if it is not there. So the same request always gets the same text, also at temperature 1.
- `max_tokens` is 256 if it is not there, or less if the context has less room.
- `user` has no effect. Only the key says who the user is.

A request can have at most 65,536 bytes, and a client has 10 seconds to send it. The prompt and the answer together can have at most 1,024 tokens. The server refuses a request that does not fit, and never cuts it. It answers one request at a time and closes the connection after each one. The cache holds 32 contexts. When it is full, the server still answers but saves nothing more, because removing old entries is not part of this checkpoint.

The server prints one line for each request, with the user number and counts of tokens. It never prints a key or the text of a chat.

## What the engine does

A model reads a prompt one token at a time. What it remembers of the tokens is its context, here a list of bytes. If two prompts start alike, the engine can reuse the context of the part that they share, so the model does not read that part again.

| Function | What it does |
|---|---|
| `answer(user, prompt, limit, choice)` | Loads the longest start of the prompt that is saved for `user` or for the public, has the model read the rest, saves the prompt's context for `user`, and writes up to `limit` tokens. `choice` has the temperature, `top_p` and the seed. |
| `begin(user, prompt)` and `one_more(choice)` | The two halves of `answer`. The server uses them, so that it can send each token when it is there. |
| `save_public(tokens)` | Saves a context that everybody can reuse. It is for the operator, and starts from an empty context. |
| `forget(user, prompt)` | Deletes what `user` saved for exactly this prompt. |

One block of the cache holds one whole context. If the cache is full or the context is too long, `answer` still answers and saves nothing. It also saves nothing if it reused a context for the whole prompt, because that context is already there.

## What the cache does

`Cache::new` allocates a fixed number of blocks, all of the same size, and no other function adds a block. Each entry has an owner (one user, or the public), a list of tokens (`u32` numbers), and data (bytes). The data goes into one block that no other entry uses.

| Function | What it does |
|---|---|
| `Cache::new(blocks, block_size)` | Makes an empty cache. |
| `insert(user, tokens, bytes)` | Saves an entry that only `user` can read. It returns `Stored`, `Full` or `TooLong`. |
| `insert_public(tokens, bytes)` | Saves an entry that everybody can read. It returns the same three answers. |
| `lookup(user, tokens)` | Returns the data of the oldest entry with these tokens that `user` may read, or nothing. |
| `delete(user, tokens)` | Deletes every private entry of `user` with these tokens, and says whether there was one. |
| `delete_public(tokens)` | Does the same for public entries. It is for the operator of the cache. |

A delete writes zeros over the block and puts it on a list of free blocks. The next insert takes a block from that list.

## What is proved

A contract is a promise that is written next to a function. A proof shows that the promise holds for every input, where a test shows it for a few. The contracts are the `ensures` lines in [`src/lib.rt`](src/lib.rt), [`engine/src/lib.rt`](engine/src/lib.rt) and [`server/src/lib.rt`](server/src/lib.rt). An invariant is a fact about the cache that every function has to keep true, and the invariants are the `ghost` lines of `Cache` in the first file. They use the definitions in the `specs/Lib.antt` file of each crate.

### The cache

| Rule | In plain words | Where |
|---|---|---|
| Isolation and exact match | What `lookup` returns is the data of one saved entry. That entry is public or belongs to the caller, and has exactly the token list that the caller asked for. | `found` on `lookup` |
| Exact data | Those bytes are exactly the bytes that were saved. They never include leftover bytes from an earlier entry. | `found` on `lookup`, `honest` on `insert` |
| Usefulness | If the cache has an entry that matches and that the caller may read, `lookup` does not return nothing. | `useful` on `lookup` |
| No influence | What `lookup` returns depends only on the tokens and on the entries that the caller may read. So the private entries of other users cannot change it. | `no_influence` on `lookup` |
| Honest inserts | A successful insert adds one entry with the right owner, tokens and data and changes no other entry. A refused insert changes nothing. | `honest`, `full`, `too_long` and `unchanged` on `insert` |
| No sharing | Two entries never use the same block. | invariant `no_sharing` |
| Honest delete | A delete removes the caller's entries with these tokens, changes no other entry, and leaves none of them to be found. | `honest`, `gone` and `told` on `delete` |
| Scrubbing | Every byte of a free block is zero, and so is every byte of a used block after the data. | invariants `free_scrubbed` and `rest_scrubbed` |
| Reuse | An insert reports `Full` only when an entry uses each block. So a deleted block can be used again. | `no_free_block` on `insert`, invariant `held_once` |

The build also proves that every function of the cache ends, never panics, and never reads or writes memory outside its own data.

### The engine

| Rule | In plain words | Where |
|---|---|---|
| Right context | The model starts from an empty context, or from exactly the bytes of one saved entry. That entry is public or belongs to the caller, and its tokens are the start of this prompt. | `right_context` on `start`, `begin` and `answer` |
| Honest saving | `answer` adds at most one entry. It belongs to the caller, and has exactly the prompt's tokens and the context that the model made from them. | `honest` on `keep`, `right_context` on `begin` and `answer` |
| Clean start | When a context is loaded, the working memory holds exactly its bytes, whatever it held before. | `clean` on `load` |
| No influence | How many tokens the engine reuses depends only on the prompt and on the entries that the caller may read. | `no_influence` on `start`, `begin` and `answer` |
| As without a cache | If every saved context is one that the model can make from its tokens, the text is one that the model can write for this prompt with no cache. Every function of the engine keeps the saved contexts that way. | `as_uncached` on `answer`, `stays_made` |

The engine is proved for every model that fits its `Network` trait, a list of the two functions that a model needs. The trait lets a proof talk about which context a model can make from another one, and which token it can choose. The proof does not know what the real model's math does, so for that model we claim only that the engine hands it the right bytes. If a model could give two results for the same input, "as without a cache" allows either one.

The engine and the model can panic, which means that the program stops. For example, the model does so if a size does not fit. The proofs then say nothing about an answer, because there is none.

No function has a `requires` clause, which is a condition that the caller must meet first. So the proofs leave out no input.

### The server

All of these are contracts of one function, `respond`. It takes the engine and the bytes of a request, and it gives the bytes of the response to a `Sink`, which is a place to write to.

| Rule | In plain words | Where |
|---|---|---|
| Right user | If the model answers, the request has one `Authorization` label in its head, and the whole key there is a key of the key file. The engine works for the user of that key. | `right_user` |
| Clear refusals | If the request is refused, the model does not run, and the engine and its cache stay exactly as they were. The response is one fixed text for that kind of refusal. | `plain` |
| Right answer | The prompt comes from the messages of this request, whole and not cut, and it fits together with the answer. The response is made only from the tokens that the engine wrote for this prompt, and from their counts. Nothing from another request is in it. | `right_answer` |
| No public saves | A request adds at most one entry, and that entry belongs to its own user. | `right_answer` |
| Rules stay | Saved contexts stay ones that the model can make from their tokens. The keys, the model and the limit never change. | `stays_made`, `settings` |
| Safe reading | For all bytes, the functions that find the end, the size and the key of a request, and the one that reads its body, end without a panic. | `#[total]` in [`server/src/read.rt`](server/src/read.rt), [`server/src/show.rt`](server/src/show.rt) and [`server/src/lib.rt`](server/src/lib.rt) |

The proof covers every format and every model that fit the traits `Format` and `Voice`. So it does not say that our JSON is right JSON, or that our tokenizer is right. Those two are tested.

`respond` as a whole has no promise that it never panics, because the model and the engine can. The short function `admit`, which calls the reading functions in order, has none either: Rattle does not allow that promise for a function that works with every `Format`. The proof does show that each place where `admit` cuts a piece out of the request is inside the request.

### Facts about Ana and Ben

The two demo programs prove four more facts from these contracts alone.

- For every prompt that only Ana saved, Ben finds nothing.
- In a cache with one block, Ana saves a secret and deletes it, and then Ben saves his own bytes. Ben reads exactly his own bytes, for every secret and for all bytes of his that fit in the block.
- For every cache, what Ben finds is the same before and after Ana saves something.
- In a new engine, Ben reuses 0 tokens after Ana's request, for every model and all prompts.

### What changed since checkpoint 3

No rule became weaker. One contract has a new input: the model's `next(context)` is now `next(context, choice)`, because the next token now depends on the temperature, `top_p` and the seed. `answer` is now made of `begin` and `one_more`, and keeps all of its contracts.

## What is only tested

- The chat model's math. We compared it with the Python library transformers 5.27.1 on one machine, and the answers of that library are in `reference/`. In 10 prompts with 64 steps each, the likeliest token was the same in all 640 steps, and the largest difference between two scores was 0.00009.
- The chat model's tokenizer. For 400 texts, our tokens are the same as the reference's. Its table of letters is from Unicode 13, so newer letters can get other tokens.
- The loop in [`serve/src/net.rt`](serve/src/net.rt) that accepts a connection, reads a request and writes the response. It is as small as we could make it, and it has no proof. A real run with `curl` in [`serve/demo.sh`](serve/demo.sh) tests it.
- The option `--share-system-text`. We ran it once by hand: Ana and Ben each reused the 21 public tokens in their first request. `verify.sh` does not test it.
- Reading the key file, the JSON format of the responses, and the time limit.
- That the server survives damaged requests. The tests give 120,000 damaged or random ones to `respond`, and the demo sends 20,000 more over the network.
- The small model's math. With no prompt, the model writes the sample text in [its own readme](https://huggingface.co/karpathy/tinyllamas/tree/0bd21da7698eaf29a0d7de3992de8a46ef624add/stories260K), byte for byte. That is one text.
- That the real model writes the same tokens with and without the cache. We ran six prompts with 24 new tokens each:

| User | Tokens in the prompt | From the cache | Read by the model | Same new tokens |
|---|---|---|---|---|
| Ana | 27 | 16 | 11 | Yes |
| Ana | 37 | 27 | 10 | Yes |
| Ana | 37 | 37 | 0 | Yes |
| Ben | 27 | 16 | 11 | Yes |
| Ben | 35 | 27 | 8 | Yes |
| Ben | 16 | 16 | 0 | Yes |

The cache saved 139 of the 179 prompt tokens from being read again. The first 16 tokens are a public entry.

- The small model's tokenizer.

## How to rebuild

You need a [Modal](https://modal.com) account and its command line tool. We used version 1.7.1. Run this in the project's folder:

```sh
modal run --env claude modal_build.py
```

If your Modal environment has another name, change `claude`. The command starts one CPU machine with 12 cores and 32 GB of memory. When the command ends, the machine stops. If every step below gives the expected result, the exit status is 0. Otherwise it is not 0. The whole run took about 10 minutes. The clean build in step 3 took between 3 and 6 of them, depending on the machine.

1. It makes sure that the compiler is the pinned one. The image also refuses a download whose SHA-256 checksum is wrong, such as a changed model file.
2. It searches our text for unsafe code, foreign code, axioms, unproved parts and `requires` clauses. An axiom is a statement that is assumed without a proof.
3. It builds everything from nothing, with every proof. This includes the proofs of Rattle's own library.
4. It makes sure that the build reported no axiom.
5. It runs the ordinary tests.
6. It runs the two demos of the earlier checkpoints. The second one runs the small model, and stops with an error if a text or a count is not the expected one.
7. It compares the chat model with the reference, and runs a chat with and without the cache.
8. It starts the server and talks to it with `curl`: Ana and Ben chat, one answer is streamed, and each kind of refusal is shown.
9. It adds an unfinished proof and then an axiom to a copy of our proofs, and makes sure that the build refuses each one.
10. It plants 20 bugs, one at a time.

The steps are in [`verify.sh`](verify.sh).

## The planted bugs

Each patch in [`bugs/`](bugs) breaks one rule. To count as a refusal, the build has to report exactly one error, in the expected function, and the expected contract has to be among the goals that it lists as unproved. We wrote the proofs of some server contracts by hand. For those, the one error has to be in the proof of the expected contract, at the step that the bug makes false.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| `lookup` does not look at the owner | Isolation | Refused at `isolation` | Yes, 5 of 18 tests fail |
| `lookup` compares hashes and not tokens | Exact match | Refused at `exact` | No, all 18 tests pass |
| `lookup` always returns nothing | Usefulness | Refused at `useful` | Yes, 13 of 18 tests fail |
| `insert` saves a private entry as public | Honest inserts | Refused at `honest` | Yes, 9 of 18 tests fail |
| `delete` does not write zeros over the block | Scrubbing | Refused at `scrubbed` | Yes, 1 of 18 tests fails |
| `lookup` returns the whole block | Exact data | Refused at `exact_data` | Yes, 12 of 18 tests fail |
| `delete` does not look at the owner | Honest delete | Refused at `owner_and_tokens` | Yes, 3 of 18 tests fail |
| `delete` stops after the first match, so a second copy can still be found | Honest delete | Refused at `honest` | Yes, 1 of 18 tests fails |
| `insert` always picks block 0, even when an entry uses it | No sharing | Refused at `unused` | Yes, 8 of 18 tests fail |
| `lookup` first tries the last entry, so an entry that Ana adds can change which of Ben's two matches he gets | No influence | Refused at `first` | Yes, 2 of 18 tests fail |
| The engine looks up `user % 1024`, so users 1 and 1025 share entries | Right context | Refused at `right_context` | Yes, 1 of 14 tests fails |
| The engine saves a private context as public | Honest saving | Refused at `honest` | Yes, 4 of 14 tests fail |
| The engine looks up the end of the prompt and not its start | Right context | Refused at `right_context` | Yes, 5 of 14 tests fail |
| The engine does not clear the working memory | Clean start | Refused at `clean` | Yes, 3 of 14 tests fail |
| The server takes a request with no key as user 0 | Right user | Refused at `right_user` | Yes, 3 of 15 tests fail |
| A key matches if it is only the start of a real key | Right user | Refused at `exact` | Yes, 1 of 15 tests fails |
| The server keeps the user of the last request | Right user | Refused at `right_user` | Yes, 9 of 15 tests fail |
| The server cuts a prompt that is too long and answers anyway | Right answer | Refused at `right_answer` | Yes, 1 of 15 tests fails |
| The response starts with the last bytes of the previous response | Right answer | Refused at `right_answer` | Yes, 2 of 15 tests fail |
| Each request saves its context as public | No public saves | Refused at `right_answer` | Yes, 8 of 15 tests fail |

The cache has 18 tests, the engine has 14 and the server has 15. The first ten bugs are in the cache, the next four in the engine, and the last six in the server.

A hash turns a list into one number, so two lists can share a hash. The tests miss the second bug because none of their lists do. It is still a real bug: the lists `[3342619368, 1]` and `[1581011689, 2902459122]` share a hash. If the buggy cache holds an entry for the first list and a user asks for the second, it returns that entry. We ran that case by hand, and the correct cache returns nothing. The case is not in the tests, because we found it only after we wrote them, with a search for two lists that share a hash.

Seven patches also change our proofs. The second adds a definition and a loop invariant for its new hash function. The eighth bug changes the shape of a loop, so its patch adapts the proof of that loop, and only the broken promise is left. The ninth removes the proof of a promise that the bug makes false. The build then reports that promise, `last`, next to `unused`. The patches of bugs 15, 16, 18 and 19 adapt the server's proofs to code that moved, so that only the false step is left.

A buggy crate has no proof, so the script runs the tests on it in a build without proofs. Those builds show only what the tests catch. They are never evidence that the code is correct.

## What we trust

The proof is only as good as the parts below. If one of them is wrong, a promise can fail even though the build passes.

- The contracts, the invariants, and the definitions in the three `specs/Lib.antt` files. A person has to read them and agree that they say the right thing.
- That `Json` and `Speaker`, the parts that connect the server to JSON and to the chat model, remember nothing between requests. Their functions only borrow them for reading, and no contract states it.
- That the model remembers nothing outside its context. The engine lends the model its weights only for reading, and `Model` has no field that such a borrower can change. We saw this by reading the code, and no contract states it.
- Rattle's proof checker, its front end (the part that reads the source), and its models of the processor and of Linux. Rattle is a research preview. Its authors say that they know of bugs in the front end and expect more. Its [threat model](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md) has the list.
- The prebuilt compiler. It is an unofficial build from [rattle-school](https://github.com/rattle-school/rattle-toolchain), and Anthropic did not make it. The checksum shows that the file is the one that we chose. It does not show that the file matches Anthropic's source, and we did not rebuild it to find out.
- Bazel (the build tool), Modal, and the hardware.

Bazel's strictest isolation does not work inside a Modal container, so `.bazelrc` selects a weaker one, `processwrapper-sandbox`. This changes how build steps are kept apart. It does not skip a proof.

## What is not covered

- Encryption, and keys that are stolen or shared. Whoever has a key is that user.
- The time that the search for a key takes. It compares the keys one by one, so a client that measures time can learn something about them. Use long random keys.
- Clients that keep the server busy. It answers one request at a time, so one user can make the others wait.
- Timing of the engine. A prompt whose context is saved gets an answer faster, so anybody can find out which starts are public. How much the engine reuses never depends on another user's private entries, but the time for a lookup does.
- Timing of the cache. If the cache holds more entries, a lookup usually takes longer, even if the caller may not read those entries. So a user who measures time can learn something about how full the cache is.
- The shared capacity. When an insert returns `Full`, a user learns that the other users hold all of the other blocks. The contracts allow this, and `answer` reports it through `stored`.
- What the loop does with a response. The proof says which bytes `respond` gives to the connection that it got. That this is the connection that the request came from is only tested.
- What the model learned. If a secret was in its training text, it can write that secret for anybody.
- Copies outside the blocks. A delete scrubs the block, but it does not scrub the list of tokens, the engine's working memory, or copies that the processor or the operating system made. When the whole cache goes away, its blocks return to the memory allocator without a scrub.
- Who may call `save_public` and `delete_public` on a bare engine or cache. The server never lets a request do it, but other programs have to take care of that themselves. A secret that the operator makes public is public.
- Other ways to read memory, such as a debugger, a crash dump, swap space or a flaw in the processor.
- Running out of memory or stack. The program then stops.
- Contexts over several blocks, automatic removal of old entries, threads, several requests at once, larger models, tools and images in requests, a GPU, and speed. Checkpoint 4 leaves these out. A lookup reads the entries one by one, and the engine does one lookup for each length of the prompt that it tries.
- One region of memory for the whole pool. Each block is an allocation of its own, which `Cache::new` makes.

## Files

| Path | Contents |
|---|---|
| `src/lib.rt` | The cache, its contracts and its invariants |
| `src/tests.rt` | The ordinary tests |
| `specs/Lib.antt` | The definitions that the contracts use |
| `proofs/Invariants.antt` | The loop invariants (facts that hold on each turn of a loop) |
| `proofs/Lemmas.antt` | Small facts about lists, blocks and entries |
| `proofs/Lib.antt` | The proofs that we wrote by hand. Rattle's tactic, which searches for proofs, finds the rest. |
| `demo/` | Ana, Ben and a public entry in the cache alone |
| `engine/` | The engine, with its contracts, definitions, proofs and tests |
| `model/` | The Llama model and its tokenizer |
| `story/` | The real model with and without the cache, then Ana and Ben. `sample.txt` is the text from the model's readme. |
| `server/` | The server's proved part, with its contracts, definitions, proofs and tests |
| `serve/` | The server program: the loop, which is only tested, and the run with `curl` |
| `chat/` | A chat in the terminal, with no server |
| `compare/` | Compares the chat model with the reference |
| `reference/` | The reference answers, and the Python script that made them |
| `bugs/` | The planted bugs |

## License

The files in this repository are under the [Apache License 2.0](LICENSE). Rattle is a separate project, and `modal_build.py` downloads it. It also downloads the model, [`stories260K`](https://huggingface.co/karpathy/tinyllamas) by Andrej Karpathy, which has an MIT license. The chat model is [`SmolLM2-135M-Instruct`](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct) by Hugging Face, which has an Apache 2.0 license. The files of the models are not in this repository. The code in `model/` follows the file format and the steps of his [llama2.c](https://github.com/karpathy/llama2.c).
