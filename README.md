# kvproof

kvproof is a small in-memory cache that several users share. A computer checked a proof that `lookup` never returns one user's private data to another user, even when a block of memory goes from one user to the next.

It is checkpoint 2 of NoTattle, an LLM engine whose saved context (the KV cache) cannot leak between users. There is no model yet, so an entry holds a list of tokens and some bytes that stand for the saved context.

The code and its proofs are written in [Rattle](https://github.com/anthropics/rattle), a language like Rust that refuses to build a program until its promises are proved.

## What the cache does

`Cache::new` allocates a fixed number of blocks, all of the same size, and no other function adds a block. Each entry has an owner (one user, or the public), a list of tokens (`u32` numbers), and data (bytes). The data goes into one block that no other entry uses.

| Function | What it does |
|---|---|
| `Cache::new(blocks, block_size)` | Makes an empty cache. |
| `insert(user, tokens, bytes)` | Saves an entry that only `user` can read. It returns `Stored`, `Full` or `TooLong`. |
| `insert_public(tokens, bytes)` | Saves an entry that everybody can read. It returns the same three answers. |
| `lookup(user, tokens)` | Returns the data of an entry with these tokens that `user` may read, or nothing. |
| `delete(user, tokens)` | Deletes every private entry of `user` with these tokens, and says whether there was one. |
| `delete_public(tokens)` | Does the same for public entries. It is for the operator of the cache. |

A delete writes zeros over the block and puts it on a list of free blocks. The next insert takes a block from that list.

## What is proved

A contract is a promise that is written next to a function. A proof shows that the promise holds for every input, where a test shows it for a few. The contracts are the `ensures` lines in [`src/lib.rt`](src/lib.rt). An invariant is a fact about the cache that every function has to keep true, and the invariants are the `ghost` lines of `Cache` in the same file. Both use the definitions in [`specs/Lib.antt`](specs/Lib.antt).

| Rule | In plain words | Where |
|---|---|---|
| Isolation and exact match | What `lookup` returns is the data of one saved entry. That entry is public or belongs to the caller, and has exactly the token list that the caller asked for. | `found` on `lookup` |
| Exact data | Those bytes are exactly the bytes that were saved. They never include leftover bytes from an earlier entry. | `found` on `lookup`, `honest` on `insert` |
| Usefulness | If the cache has an entry that matches and that the caller may read, `lookup` does not return nothing. | `useful` on `lookup` |
| Honest inserts | A successful insert adds one entry with the right owner, tokens and data and changes no other entry. A refused insert changes nothing. | `honest`, `full`, `too_long` and `unchanged` on `insert` |
| No sharing | Two entries never use the same block. | invariant `no_sharing` |
| Honest delete | A delete removes the caller's entries with these tokens, changes no other entry, and leaves none of them to be found. | `honest`, `gone` and `told` on `delete` |
| Scrubbing | Every byte of a free block is zero, and so is every byte of a used block after the data. | invariants `free_scrubbed` and `rest_scrubbed` |
| Reuse | An insert reports `Full` only when an entry uses each block. So a deleted block can be used again. | `no_free_block` on `insert`, invariant `held_once` |

The build also proves that every function of the cache ends, never panics, and never reads or writes memory outside its own data.

No function has a `requires` clause, which is a condition that the caller must meet first. So the proofs leave out no input.

The demo proves two more facts from these contracts alone. For every prompt that only Ana saved, Ben finds nothing. In a cache with one block, Ana saves a secret and deletes it, and then Ben saves his own bytes. Ben reads exactly his own bytes, for every secret and for all bytes of his that fit in the block.

### What changed since checkpoint 1

No old rule became weaker. Three contracts have a new form, because `lookup` now returns bytes and not an entry.

| Old contract | New contract |
|---|---|
| `isolation`, `exact` and `stored` on `lookup`: three separate facts about the entry that it returned | `found`: one saved entry has all of these facts at once, and its data is the bytes that `lookup` returned |
| `full`: `Full` exactly when the number of entries equals the capacity | The same, and the capacity is the number of blocks. `no_free_block` is new. |
| `unchanged`: `Full` leaves the entries as they were | `Full` and `TooLong` leave the entries and all blocks as they were |

`useful`, `honest` and `capacity` say the same as before, with bytes in place of the number.

## How to rebuild

You need a [Modal](https://modal.com) account and its command line tool. We used version 1.7.1. Run this in the project's folder:

```sh
modal run --env claude modal_build.py
```

If your Modal environment has another name, change `claude`. The command starts one CPU machine with 12 cores and 32 GB of memory. When the command ends, the machine stops. If every step below gives the expected result, the exit status is 0. Otherwise it is not 0. The clean build in step 3 takes about 4 minutes.

1. It makes sure that the compiler is the pinned one. The image also refuses a download whose SHA-256 checksum is wrong.
2. It searches our text for unsafe code, foreign code, axioms, unproved parts and `requires` clauses. An axiom is a statement that is assumed without a proof.
3. It builds everything from nothing, with every proof. This includes the proofs of Rattle's own library.
4. It makes sure that the build reported no axiom.
5. It runs the ordinary tests.
6. It runs the demo.
7. It adds an unfinished proof and then an axiom to a copy of our proofs, and makes sure that the build refuses each one.
8. It plants nine bugs, one at a time.

The steps are in [`verify.sh`](verify.sh).

## The planted bugs

Each patch in [`bugs/`](bugs) breaks one rule. To count as a refusal, the build has to report exactly one error, in the expected function, and the expected contract has to be among the goals that it lists as unproved.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| `lookup` does not look at the owner | Isolation | Refused at `isolation` | Yes, 3 of 16 tests fail |
| `lookup` compares hashes and not tokens | Exact match | Refused at `exact` | No, all 16 tests pass |
| `lookup` always returns nothing | Usefulness | Refused at `useful` | Yes, 11 of 16 tests fail |
| `insert` saves a private entry as public | Honest inserts | Refused at `honest` | Yes, 7 of 16 tests fail |
| `delete` does not write zeros over the block | Scrubbing | Refused at `scrubbed` | Yes, 1 of 16 tests fails |
| `lookup` returns the whole block | Exact data | Refused at `exact_data` | Yes, 10 of 16 tests fail |
| `delete` does not look at the owner | Honest delete | Refused at `owner_and_tokens` | Yes, 2 of 16 tests fail |
| `delete` stops after the first match, so a second copy can still be found | Honest delete | Refused at `honest` | Yes, 1 of 16 tests fails |
| `insert` always picks block 0, even when an entry uses it | No sharing | Refused at `unused` | Yes, 6 of 16 tests fail |

A hash turns a list into one number, so two lists can share a hash. The tests miss the second bug because none of their lists do. It is still a real bug: the lists `[3342619368, 1]` and `[1581011689, 2902459122]` share a hash. If the buggy cache holds an entry for the first list and a user asks for the second, it returns that entry. We ran that case by hand, and the correct cache returns nothing. The case is not in the tests, because we found it only after we wrote them, with a search for two lists that share a hash.

Two patches also change our proofs. The eighth bug changes the shape of a loop, so its patch adapts the proof of that loop, and only the broken promise is left. The ninth removes the proof of a promise that the bug makes false. The build then reports that promise, `last`, next to `unused`.

A buggy cache has no proof, so the script runs the tests on it in a build without proofs. Those builds show only what the tests catch. They are never evidence that the cache is correct.

## What we trust

The proof is only as good as the parts below. If one of them is wrong, a promise can fail even though the build passes.

- The contracts, the invariants, and the definitions in `specs/Lib.antt`. A person has to read them and agree that they say the right thing.
- Rattle's proof checker, its front end (the part that reads the source), and its models of the processor and of Linux. Rattle is a research preview. Its authors say that they know of bugs in the front end and expect more. Its [threat model](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md) has the list.
- The prebuilt compiler. It is an unofficial build from [rattle-school](https://github.com/rattle-school/rattle-toolchain), and Anthropic did not make it. The checksum shows that the file is the one that we chose. It does not show that the file matches Anthropic's source, and we did not rebuild it to find out.
- Bazel (the build tool), Modal, and the hardware.

Bazel's strictest isolation does not work inside a Modal container, so `.bazelrc` selects a weaker one, `processwrapper-sandbox`. This changes how build steps are kept apart. It does not skip a proof.

## What is not covered

- Who the caller is. The cache believes the user number that it is given, so the program around it has to authenticate users.
- Timing. If the cache holds more entries, a lookup usually takes longer, even if the caller may not read those entries. So a user who measures time can learn something about how full the cache is.
- The shared capacity. When an insert returns `Full`, a user learns that the other users hold all of the other blocks. The contracts allow this.
- Which match is returned. If two readable entries have the same tokens, the contracts allow either one. The code returns the older one.
- What the program does with the bytes after `lookup` returns them, such as printing them to the wrong person.
- Copies outside the blocks. A delete scrubs the block, but it does not scrub the list of tokens, the bytes that the caller passed to `insert`, or copies that the processor or the operating system made. When the whole cache goes away, its blocks return to the memory allocator without a scrub.
- Who may call `delete_public`. Any code that holds the cache can call it, so the program around it has to keep it for the operator.
- Other ways to read memory, such as a debugger, a crash dump, swap space or a flaw in the processor.
- Running out of memory or stack. The program then stops.
- Entries over several blocks, automatic removal of old entries, threads, a server, a model, a GPU, and speed. Checkpoint 2 leaves these out. A lookup reads the entries one by one.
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
| `demo/` | Ana, Ben and a public entry |
| `bugs/` | The planted bugs |

## License

The files in this repository are under the [Apache License 2.0](LICENSE). Rattle is a separate project, and `modal_build.py` downloads it.
