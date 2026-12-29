# kvproof

kvproof is a small in-memory cache that several users share. A computer checked a proof that `lookup` never returns one user's private entry to another user.

It is checkpoint 1 of NoTattle, an LLM engine whose saved context (the KV cache) cannot leak between users. There is no model yet, so an entry holds a list of tokens and one number that stands for the saved context.

The code and its proofs are written in [Rattle](https://github.com/anthropics/rattle), a language like Rust that refuses to build a program until its promises are proved.

## What the cache does

A cache has a fixed capacity. Each entry has an owner (one user, or the public), a list of tokens (`u32` numbers), and a payload (one `u64` number).

| Function | What it does |
|---|---|
| `Cache::new(capacity)` | Makes an empty cache. |
| `insert(user, tokens, payload)` | Saves an entry that only `user` can read. It returns `Stored` or `Full`. |
| `insert_public(tokens, payload)` | Saves an entry that everybody can read. It returns `Stored` or `Full`. |
| `lookup(user, tokens)` | Returns an entry with these tokens that `user` may read, or nothing. |

## What is proved

A contract is a promise that is written next to a function. A proof shows that the promise holds for every input, where a test shows it for a few. The contracts are the `ensures` lines in [`src/lib.rt`](src/lib.rt), and they use one definition from [`specs/Lib.antt`](specs/Lib.antt), which says who may read an entry.

| Rule | In plain words | Contracts |
|---|---|---|
| Isolation | What `lookup` returns is a real entry of the cache, and it is public or belongs to the caller. | `isolation`, `stored` |
| Exact match | What `lookup` returns has exactly the token list that the caller asked for. | `exact` |
| Usefulness | If the cache has an entry that matches and that the caller may read, `lookup` does not return nothing. | `useful` |
| Honest inserts | A successful insert adds one entry with the right owner, tokens and payload and changes no other entry. If there is no room, and only then, an insert reports `Full` and changes nothing. | `honest`, `full`, `unchanged`, `capacity` |

The build also proves that every function of the cache ends, never panics, and never reads or writes memory outside its own data. The number of entries never exceeds the capacity.

No function has a `requires` clause, which is a condition that the caller must meet first. So the proofs leave out no input.

The demo proves two more facts from these contracts alone. For every prompt that only Ana saved, Ben finds nothing, and Ana finds her entry.

## How to rebuild

You need a [Modal](https://modal.com) account and its command line tool. We used version 1.7.1. Run this in the project's folder:

```sh
modal run --env claude modal_build.py
```

If your Modal environment has another name, change `claude`. The command starts one CPU machine with 12 cores and 32 GB of memory. When the command ends, the machine stops. If every step below gives the expected result, the exit status is 0. Otherwise it is not 0. In our run on 2026-12-29, the clean build in step 3 took 267 seconds.

1. It makes sure that the compiler is the pinned one. The image also refuses a download whose SHA-256 checksum is wrong.
2. It searches our text for unsafe code, foreign code, axioms, unproved parts and `requires` clauses. An axiom is a statement that is assumed without a proof.
3. It builds everything from nothing, with every proof. This includes the proofs of Rattle's own library.
4. It makes sure that the build reported no axiom.
5. It runs the ordinary tests.
6. It runs the demo.
7. It adds an unfinished proof and then an axiom to a copy of our proofs, and makes sure that the build refuses each one.
8. It plants four bugs, one at a time.

The steps are in [`verify.sh`](verify.sh).

## The planted bugs

Each patch in [`bugs/`](bugs) breaks one rule. To count as a refusal, the build has to report exactly one error, in the expected function, for the expected contract.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| `lookup` does not look at the owner | Isolation | Refused at `isolation` | Yes, 2 of 8 tests fail |
| `lookup` compares hashes and not tokens | Exact match | Refused at `exact` | No, all 8 tests pass |
| `lookup` always returns nothing | Usefulness | Refused at `useful` | Yes, 5 of 8 tests fail |
| `insert` saves a private entry as public | Honest inserts | Refused at `honest` | Yes, 2 of 8 tests fail |

A hash turns a list into one number, so two lists can share a hash. The tests miss the second bug because none of their lists do. It is still a real bug: the lists `[3342619368, 1]` and `[1581011689, 2902459122]` share a hash. If the buggy cache holds an entry for the first list and a user asks for the second, it returns that entry. We ran that case by hand, and the correct cache returns nothing. The case is not in the tests, because we found it only after we wrote them, with a search for two lists that share a hash.

A buggy cache has no proof, so the script runs the tests on it in a build without proofs. Those builds show only what the tests catch. They are never evidence that the cache is correct.

## What we trust

The proof is only as good as the parts below. If one of them is wrong, a promise can fail even though the build passes.

- The contracts and the definition of `CanRead`. A person has to read them and agree that they say the right thing.
- Rattle's proof checker, its front end (the part that reads the source), and its models of the processor and of Linux. Rattle is a research preview. Its authors say that they know of bugs in the front end and expect more. Its [threat model](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md) has the list.
- The prebuilt compiler. It is an unofficial build from [rattle-school](https://github.com/rattle-school/rattle-toolchain), and Anthropic did not make it. The checksum shows that the file is the one that we chose. It does not show that the file matches Anthropic's source, and we did not rebuild it to find out.
- Bazel (the build tool), Modal, and the hardware.

Bazel's strictest isolation does not work inside a Modal container, so `.bazelrc` selects a weaker one, `processwrapper-sandbox`. This changes how build steps are kept apart. It does not skip a proof.

## What is not covered

- Who the caller is. The cache believes the user number that it is given, so the program around it has to authenticate users.
- Timing. If the cache holds more entries, a lookup usually takes longer, even if the caller may not read those entries. So a user who measures time can learn something about how full the cache is.
- The shared capacity. When an insert returns `Full`, a user learns how many entries the other users saved in total. The contracts allow this.
- Which match is returned. If two readable entries have the same tokens, the contracts allow either one. The code returns the older one.
- What the program does with an entry after `lookup` returns it, such as printing it to the wrong person.
- Other ways to read memory, such as a debugger, a crash dump, swap space or a flaw in the processor.
- Running out of memory or stack. The program then stops.
- Deletion, reuse of memory, threads, a server, a model, a GPU, and speed. Checkpoint 1 leaves these out. A lookup reads the entries one by one.

## Files

| Path | Contents |
|---|---|
| `src/lib.rt` | The cache and its contracts |
| `src/tests.rt` | The ordinary tests |
| `specs/Lib.antt` | The definition of who may read an entry |
| `proofs/` | The loop invariant (a fact that holds on each turn of the loop) and the proof of `useful`. Rattle's tactic, which searches for proofs, finds the rest. |
| `demo/` | Ana, Ben and a public entry |
| `bugs/` | The planted bugs |

## License

The files in this repository are under the [Apache License 2.0](LICENSE). Rattle is a separate project, and `modal_build.py` downloads it.
