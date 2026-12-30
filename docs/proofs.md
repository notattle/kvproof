# What is proved, and what is not

This page has the exact claims of NoTattle: the proved rules, what is only tested, what we trust, and what is not covered.

- [The threats](#the-threats)
- [What is proved](#what-is-proved)
- [What is only tested](#what-is-only-tested)
- [What we trust](#what-we-trust)
- [What is not covered](#what-is-not-covered)

## The threats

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
| A user makes a context public | No request can do that. Only the operator can, when the server starts. | No public saves, Only the operator's text |
| Memory goes to a new request while an old one still uses it | The block manager gives a block away only if no request and no running work holds it. A cancel does not free a block that work still writes. | No early reuse |
| A late message about old work changes new work | Each request and each piece of work gets a number that is never used again. A message with an old number changes nothing. | Late messages |
| A request reuses a block that is not filled yet, or waits because of another user | A request with the same beginning as a running one waits for it. It only waits for a request of its own user or for public text, and no longer than that request runs and is not broken. | Right wait |
| The reuse count tells a user what others wrote | How much is reused depends only on the prompt and on entries that this user may read. | No influence |

## What is proved

A contract is a promise that is written next to a function. A proof shows that the promise holds for every input, where a test shows it for a few. The contracts are the `ensures` lines in [`src/lib.rt`](../cache/src/lib.rt), [`engine/src/lib.rt`](../engine/src/lib.rt), [`server/src/lib.rt`](../server/src/lib.rt) and [`blocks/src/lib.rt`](../blocks/src/lib.rt). An invariant is a fact that every function has to keep true, and the invariants are the `ghost` lines of `Cache` in the first file and of `Manager` in the last one. They use the definitions in the `specs/Lib.antt` file of each crate.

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
| Safe reading | For all bytes, the functions that find the end, the size and the key of a request, and the one that reads its body, end without a panic. | `#[total]` in [`server/src/read.rt`](../server/src/read.rt), [`server/src/show.rt`](../server/src/show.rt) and [`server/src/lib.rt`](../server/src/lib.rt) |

The proof covers every format and every model that fit the traits `Format` and `Voice`. So it does not say that our JSON is right JSON, or that our tokenizer is right. Those two are tested.

`respond` as a whole has no promise that it never panics, because the model and the engine can. The short function `admit`, which calls the reading functions in order, has none either: Rattle does not allow that promise for a function that works with every `Format`. The proof does show that each place where `admit` cuts a piece out of the request is inside the request.

### The block manager

The block manager decides which request may use which block of cache memory while many requests run at once. It never touches the memory itself. The engine tells it what happens, and it answers with block numbers. "Work" is a step of the model or a transfer, so anything that reads or writes blocks for some time.

These rules hold after every sequence of messages, of any length, because each message keeps the invariants true.

| Rule | In plain words | Where |
|---|---|---|
| Right content | A request is only told to reuse a block that was reported as filled, for the same user or for everybody, with exactly the same tokens from the start of the text. The manager compares the tokens and not a hash. | `right` on `start`, `look` and `find`, invariant `ok` |
| No early reuse | A block goes to a new use only if no request and no work holds it. So the blocks of a cancelled request stay reserved until all work on them ended. | `unused` on `grow`, `exact` on `used`, `honest` on `stop` |
| One writer | While work writes a block, nobody can find that block, and only the request of that work holds it. | invariant `one_writer` |
| Only the operator's text | A filled block for everybody holds exactly the start of the text that the operator gave at the beginning. A block of a request is for everybody only if the request's text, from its start to the end of this block, is also in the operator's text. No message changes the operator's text. | invariant `only_operator`, `right` and `longest` on `public_blocks`, `honest` on `start`, `steady` |
| Same user | All requests and all work that hold a private block belong to one user. | invariant `same_user` |
| Failure is not success | If work failed, or its request was cancelled, no block changes. A block that became filled was completed by work that went well. | `failure` and `only_right` on `end` |
| Right wait | The manager says "wait" only if a running request that isn't broken holds an unfilled block at this place, with exactly the same tokens from the start of the text, and belongs to the same user or has a public block there. If there is such a request, it says "wait". | `right` and `useful` on `wait` |
| No influence on the wait | For the same place in the text, the private requests of other users can't change whether a request waits. | `no_influence` on `wait` |
| No wait for lost work | A request that stopped is gone from the list, and one whose work failed is broken. So from the next question on, nobody waits for it. | `honest` on `stop`, `gives_up` on `end`, `right` on `wait` |
| Late messages | A message with an old, unknown or repeated number changes nothing. No number is used twice. | `late` on `grow`, `text`, `begin`, `end` and `stop`, `new_ticket`, `steady` |
| Usefulness | "Full" is only said if fewer blocks are idle than the engine asked for. If a matching filled block is there, it is found. Work that goes well, in order, makes its blocks findable. | `full` on `grow`, `longest` on `start` and `look`, `useful` on `find` and `end` |
| Safe reading | No bytes can make the reader of the messages panic or run forever. | `#![total]` in [`blocks/src/lib.rt`](../blocks/src/lib.rt) |

One request can have several pieces of work at once, and the rules hold for any number of them. New work starts where the last planned work stops (`honest` on `begin`). Work completes blocks only if it starts where the finished work stops, no earlier work can still write there, and all tokens of its blocks are known. Work that ends in the wrong order, or before its tokens are known, completes nothing (`only_right` on `end`). An engine needs this when it plans a step before the last one ended, as [vLLM does](vllm.md#two-steps-at-once).

The build proves for the whole crate that it ends and never panics. How the reader turns bytes into calls of these functions has no contract, and is only tested.

Two requests cannot wait for each other. A request that waits did not start yet, so it holds no blocks and is not in the manager's list, and `wait` only names requests in that list. That vLLM asks again at each step, and that a request which was told to wait really starts later, is only tested.

### Facts about Ana and Ben

The two demo programs prove four more facts from these contracts alone.

- For every prompt that only Ana saved, Ben finds nothing.
- In a cache with one block, Ana saves a secret and deletes it, and then Ben saves his own bytes. Ben reads exactly his own bytes, for every secret and for all bytes of his that fit in the block.
- For every cache, what Ben finds is the same before and after Ana saves something.
- In a new engine, Ben reuses 0 tokens after Ana's request, for every model and all prompts.

## What is only tested

- The package for vLLM. The adapter is Python and has no proof. It also turns the operator's text into tokens with the model's chat template. [NoTattle for vLLM](vllm.md) has the tests, which use a real web server and look at the real cache memory, on CPUs and on one kind of GPU. In these tests, vLLM has up to two steps of a request at once.
- How the reader of the messages turns bytes into calls, and the program `plug`. In the tests, 100,000 random sequences with about 5 million messages go through the reader. They have cancels, failures, late messages and requests that have to wait. After each message, the answer has to be the one that a second, slow version of the rules gives. That version is in [`blocks/src/slow.rt`](../blocks/src/slow.rt), and shares no code with the manager. The tests also give 100,000 packages of random bytes to the reader.
- The chat model's math. We compared it with the Python library transformers 5.27.1 on one machine, and the answers of that library are in `reference/`. In 10 prompts with 64 steps each, the likeliest token was the same in all 640 steps, and the largest difference between two scores was 0.00009.
- The chat model's tokenizer. For 400 texts, our tokens are the same as the reference's. Its table of letters is from Unicode 13, so newer letters can get other tokens.
- The loop in [`serve/src/net.rt`](../serve/src/net.rt) that accepts a connection, reads a request and writes the response. It is as small as we could make it, and it has no proof. A real run with `curl` in [`serve/demo.sh`](../serve/demo.sh) tests it.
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

## What we trust

The proof is only as good as the parts below. If one of them is wrong, a promise can fail even though the build passes.

- The contracts, the invariants, and the definitions in the four `specs/Lib.antt` files. A person has to read them and agree that they say the right thing.
- That `Json` and `Speaker`, the parts that connect the server to JSON and to the chat model, remember nothing between requests. Their functions only borrow them for reading, and no contract states it.
- That the model remembers nothing outside its context. The engine lends the model its weights only for reading, and `Model` has no field that such a borrower can change. We saw this by reading the code, and no contract states it.
- For the block manager, that the engine tells it the truth. With vLLM, this means that a step that is reported as ended has really ended, that a block that is reported as filled was really written from these tokens, and that the user and the tokens of a request are right, and that the public text at the start is the operator's. It also means that the model reads and writes only the blocks that the request was given. The proof is about the manager's decisions. vLLM itself is not proved, and neither is our adapter.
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
- Which block of a text a request waits for. That is the first one that it cannot find, and blocks that were forgotten to make room for others can change it.
- Old blocks that make room in the block manager. When many requests of one user need memory, idle blocks of other users are forgotten. So a user who measures time can learn that others are busy, and can make their next answers slower. No data moves between them.
- Blocks are not scrubbed by the block manager, because it never touches the memory. A request can only be told to reuse a block that was filled for it, but the old bytes of a block stay there until the engine writes over them.
- Transfers between machines. The manager has messages for them, and the tests with vLLM have none.
- In NoTattle's own engine: contexts over several blocks, automatic removal of old entries, threads, several requests at once, larger models, tools and images in requests, a GPU, and speed. A lookup reads the entries one by one, and the engine does one lookup for each length of the prompt that it tries.
- One region of memory for the whole pool. Each block is an allocation of its own, which `Cache::new` makes.
