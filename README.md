# kvproof

kvproof is an in-memory cache for the saved context of a language model, and an engine that answers prompts with it. A computer checked a proof that a request only gets context from its own user or from public entries.

It is checkpoint 3 of NoTattle, an LLM engine whose saved context (the KV cache) cannot leak between users. A small real model now runs on a CPU and keeps its context in the cache. Its math is tested, not proved.

The code and its proofs are written in [Rattle](https://github.com/anthropics/rattle), a language like Rust that refuses to build a program until its promises are proved.

There are three crates (packages of code):

| Crate | What it does | What the build proves |
|---|---|---|
| `kvproof`, in `src/` | The cache | Every contract below |
| `engine` | Finds saved context for a prompt, has the model read the rest, and saves the result | Every contract below |
| `model` | A Llama model and its tokenizer, which turns text into numbers called tokens | Only that it is memory safe |

## What the engine does

A model reads a prompt one token at a time. What it remembers of the tokens is its context, here a list of bytes. If two prompts start alike, the engine can reuse the context of the part that they share, so the model does not read that part again.

| Function | What it does |
|---|---|
| `answer(user, prompt, limit)` | Loads the longest start of the prompt that is saved for `user` or for the public, has the model read the rest, saves the prompt's context for `user`, and writes up to `limit` tokens. |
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

A contract is a promise that is written next to a function. A proof shows that the promise holds for every input, where a test shows it for a few. The contracts are the `ensures` lines in [`src/lib.rt`](src/lib.rt) and [`engine/src/lib.rt`](engine/src/lib.rt). An invariant is a fact about the cache that every function has to keep true, and the invariants are the `ghost` lines of `Cache` in the first file. They use the definitions in [`specs/Lib.antt`](specs/Lib.antt) and [`engine/specs/Lib.antt`](engine/specs/Lib.antt).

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
| Right context | The model starts from an empty context, or from exactly the bytes of one saved entry. That entry is public or belongs to the caller, and its tokens are the start of this prompt. | `right_context` on `start` and `answer` |
| Honest saving | `answer` adds at most one entry. It belongs to the caller, and has exactly the prompt's tokens and the context that the model made from them. | `honest` on `keep`, `right_context` on `answer` |
| Clean start | When a context is loaded, the working memory holds exactly its bytes, whatever it held before. | `clean` on `load` |
| No influence | How many tokens the engine reuses depends only on the prompt and on the entries that the caller may read. | `no_influence` on `start` and `answer` |
| As without a cache | If every saved context is one that the model can make from its tokens, the text is one that the model can write for this prompt with no cache. Every function of the engine keeps the saved contexts that way. | `as_uncached` on `answer`, `stays_made` |

The engine is proved for every model that fits its `Network` trait, a list of the two functions that a model needs. The trait lets a proof talk about which context a model can make from another one, and which token it can choose. The proof does not know what the real model's math does, so for that model we claim only that the engine hands it the right bytes. If a model could give two results for the same input, "as without a cache" allows either one.

The engine and the model can panic, which means that the program stops. For example, the model does so if a size does not fit. The proofs then say nothing about an answer, because there is none.

No function has a `requires` clause, which is a condition that the caller must meet first. So the proofs leave out no input.

### Facts about Ana and Ben

The two demo programs prove four more facts from these contracts alone.

- For every prompt that only Ana saved, Ben finds nothing.
- In a cache with one block, Ana saves a secret and deletes it, and then Ben saves his own bytes. Ben reads exactly his own bytes, for every secret and for all bytes of his that fit in the block.
- For every cache, what Ben finds is the same before and after Ana saves something.
- In a new engine, Ben reuses 0 tokens after Ana's request, for every model and all prompts.

### What changed since checkpoint 2

No old contract changed. `lookup` has one new contract, `no_influence`, and its helper `find` has one, `first`, which says that no earlier entry matches. Checkpoint 2 allowed `lookup` to return any match, and it now has to be the oldest.

## What is only tested

- The model's math. With no prompt, the model writes the sample text in [its own readme](https://huggingface.co/karpathy/tinyllamas/tree/0bd21da7698eaf29a0d7de3992de8a46ef624add/stories260K), byte for byte. That is one text.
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

- The tokenizer. The contracts of the engine start at tokens, not at text.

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
6. It runs the two demos. The second one runs the real model, and stops with an error if a text or a count is not the expected one.
7. It adds an unfinished proof and then an axiom to a copy of our proofs, and makes sure that the build refuses each one.
8. It plants 14 bugs, one at a time.

The steps are in [`verify.sh`](verify.sh).

## The planted bugs

Each patch in [`bugs/`](bugs) breaks one rule. To count as a refusal, the build has to report exactly one error, in the expected function, and the expected contract has to be among the goals that it lists as unproved.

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

The cache has 18 tests and the engine has 14. The first ten bugs are in the cache, and the others are in the engine.

A hash turns a list into one number, so two lists can share a hash. The tests miss the second bug because none of their lists do. It is still a real bug: the lists `[3342619368, 1]` and `[1581011689, 2902459122]` share a hash. If the buggy cache holds an entry for the first list and a user asks for the second, it returns that entry. We ran that case by hand, and the correct cache returns nothing. The case is not in the tests, because we found it only after we wrote them, with a search for two lists that share a hash.

Three patches also change our proofs. The second adds a definition and a loop invariant for its new hash function. The eighth bug changes the shape of a loop, so its patch adapts the proof of that loop, and only the broken promise is left. The ninth removes the proof of a promise that the bug makes false. The build then reports that promise, `last`, next to `unused`.

A buggy crate has no proof, so the script runs the tests on it in a build without proofs. Those builds show only what the tests catch. They are never evidence that the code is correct.

## What we trust

The proof is only as good as the parts below. If one of them is wrong, a promise can fail even though the build passes.

- The contracts, the invariants, and the definitions in the two `specs/Lib.antt` files. A person has to read them and agree that they say the right thing.
- That the model remembers nothing outside its context. The engine lends the model its weights only for reading, and `Model` has no field that such a borrower can change. We saw this by reading the code, and no contract states it.
- Rattle's proof checker, its front end (the part that reads the source), and its models of the processor and of Linux. Rattle is a research preview. Its authors say that they know of bugs in the front end and expect more. Its [threat model](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md) has the list.
- The prebuilt compiler. It is an unofficial build from [rattle-school](https://github.com/rattle-school/rattle-toolchain), and Anthropic did not make it. The checksum shows that the file is the one that we chose. It does not show that the file matches Anthropic's source, and we did not rebuild it to find out.
- Bazel (the build tool), Modal, and the hardware.

Bazel's strictest isolation does not work inside a Modal container, so `.bazelrc` selects a weaker one, `processwrapper-sandbox`. This changes how build steps are kept apart. It does not skip a proof.

## What is not covered

- Who the caller is. The cache believes the user number that it is given, so the program around it has to authenticate users.
- Timing of the engine. A prompt whose context is saved gets an answer faster, so anybody can find out which starts are public. How much the engine reuses never depends on another user's private entries, but the time for a lookup does.
- Timing of the cache. If the cache holds more entries, a lookup usually takes longer, even if the caller may not read those entries. So a user who measures time can learn something about how full the cache is.
- The shared capacity. When an insert returns `Full`, a user learns that the other users hold all of the other blocks. The contracts allow this, and `answer` reports it through `stored`.
- What the program does with an answer, such as sending it to the wrong person.
- What the model learned. If a secret was in its training text, it can write that secret for anybody.
- Copies outside the blocks. A delete scrubs the block, but it does not scrub the list of tokens, the engine's working memory, or copies that the processor or the operating system made. When the whole cache goes away, its blocks return to the memory allocator without a scrub.
- Who may call `save_public` and `delete_public`. Any code that holds the engine or the cache can call them, so the program around it has to keep them for the operator. A secret that the operator makes public is public.
- Other ways to read memory, such as a debugger, a crash dump, swap space or a flaw in the processor.
- Running out of memory or stack. The program then stops.
- Contexts over several blocks, automatic removal of old entries, threads, several requests at once, a server, random choice of tokens, larger models, a GPU, and speed. Checkpoint 3 leaves these out. A lookup reads the entries one by one, and the engine does one lookup for each length of the prompt that it tries.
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
| `bugs/` | The planted bugs |

## License

The files in this repository are under the [Apache License 2.0](LICENSE). Rattle is a separate project, and `modal_build.py` downloads it. It also downloads the model, [`stories260K`](https://huggingface.co/karpathy/tinyllamas) by Andrej Karpathy, which has an MIT license. The model's files are not in this repository. The code in `model/` follows the file format and the steps of his [llama2.c](https://github.com/karpathy/llama2.c).
