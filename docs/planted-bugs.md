# The planted bugs

To see whether the proofs notice real mistakes, we made some on purpose. Each patch in [`bugs/`](../bugs) breaks one rule, and the build has to refuse it: with an error in the function that we expect, at the promise that we expect. `verify.sh bugs` does this for all of them.

The block manager has 35 tests.

## Real bugs as planted bugs

For each of these nine, we read the public report of a real bug, and its fix if there was one. Then we made the same kind of mistake in our code. They are our versions, and not the code of vLLM or SGLang.

| Real bug | Our version | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|---|
| Two cache entries own the same memory, and removing one frees it ([SGLang issue 49361](https://github.com/sgl-project/sglang/issues/49361)) | A block with two holders counts as idle | The main promise | Refused in `mark`, at `each-preserved` | Yes, 2 of 35 tests fail |
| A cancelled request leaves blocks that were never filled, and others can find them ([vLLM issue 61768](https://github.com/vllm-project/vllm/issues/61768)) | A block counts as filled when the work on it starts, and not when it ends | The main promise | Refused in `work`, at `happens` | Yes, 11 of 35 tests fail |
| A cancel frees blocks while a transfer still writes to them ([SGLang's post](https://www.lmsys.org/blog/2026-10-26-cf-security/)) | Work stops holding its blocks when its request stops | The main promise | Refused in `used`, at `jobs-preserved` | Yes, 6 of 35 tests fail |
| A delayed transfer starts from blocks that were already released ([vLLM GHSA-4whr-rc7m-8h52](https://github.com/vllm-project/vllm/security/advisories/GHSA-4whr-rc7m-8h52)) | Work may start for a request that is gone | Late messages | Refused in `work`, at `happens` | Yes, 2 of 35 tests fail |
| A late "done" for an old transfer finishes a new one ([vLLM GHSA-h27m-wg45-v2gf](https://github.com/vllm-project/vllm/security/advisories/GHSA-h27m-wg45-v2gf)) | Only the last part of a number is compared, so new work can match the number of old work | Late messages | Refused in `job`, at `found` | Yes, 1 of 35 tests fails |
| A rejected request is handled as if its memory was filled ([Cloudflare](https://blog.cloudflare.com/kv-cache-exposure-remediation/)) | Work that failed still counts as written | The main promise | Refused in `finish`, at its invariant, at `gives_up` and at `happens` | Yes, 1 of 35 tests fails |
| Two texts with the same hash count as equal ([vLLM CVE-2025-25183](https://github.com/advisories/GHSA-rm76-4mrf-v9r8)) | The lookup compares hashes and not tokens | Right content | Refused in `find`, at `right` | No, all 35 tests pass |
| Two answers of one request read the same context from another process, and the sender gives it away after the first read ([vLLM issue 67065](https://github.com/vllm-project/vllm/issues/67065)) | The manager accepts a message that was used before | Only once | Refused in `use_once`, at `once` | Yes, 6 of 35 tests fail |
| A later turn of a request loses its user before the lookup ([vLLM GHSA-935w-9g4m-p28p](https://github.com/vllm-project/vllm/security/advisories/GHSA-935w-9g4m-p28p)) | The lookup does not look at the user | Same user | Refused in `find`, at `right` | Yes, 8 of 35 tests fail |

The real bug in the last row was in vLLM's web server, and not in its block manager. Our proof covers only the block manager, so it cannot find a mistake in the web server.

The one test that fails for the late "done", for the rejected request, for the last bug in the section about two steps at once, and for the last one about transfers is the comparison with the slow version of the rules.

## Bugs in the rule for waiting

These three are mistakes that somebody could make in the rule that lets a request wait for a running one with the same beginning. They do not come from public reports.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| A request also waits for a private request of another user | Right wait | Refused in `will_fill`, at `exact` | Yes, 2 of 35 tests fail |
| A request goes on waiting for work of a cancelled request | Right wait | Refused in `wait`, at `right` | Yes, 2 of 35 tests fail |
| A request gets a block that is not filled yet, and does not wait | Right content | Refused in `look`, at `right` | Yes, 8 of 35 tests fail |

## Bugs in the rule for public text

These two are mistakes that somebody could make in the rule that decides which text all users share. They do not come from public reports.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| A block that begins with public text and goes on with private text counts as public | Only the operator's text | Refused in `public_blocks`, at `right` | Yes, 3 of 35 tests fail |
| The manager compares a request's text with itself, and not with the operator's text, so each request makes its own text public | Only the operator's text | Refused in `start`, at the invariant and at `happens` | Yes, 12 of 35 tests fail |

## Bugs with two steps at once

An engine can start the next step of a request before the last one ended. These three are mistakes that somebody could make in that case. They do not come from public reports.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| A new step starts where the last finished step stopped, and not where the last planned one stops | One writer | Refused in `work`, at `happens` | Yes, 2 of 35 tests fail |
| The end of a later step counts for the earlier ones too, which can still write | One writer | Refused in `finish`, at its invariant and at `happens` | Yes, 2 of 35 tests fail |
| A step counts as done although its tokens are not known yet | Right content | Refused in `finish`, at its invariant and at `happens` | Yes, 1 of 35 tests fails |

One more mistake is in the test of the adapter, which has no proof: when a request stops, the adapter says that its running steps ended too. [`memory.py`](../vllm_plugin/memory.py) makes this mistake on purpose in each run with two steps at once, and has to notice that a block went to a new use too early.

## Bugs in transfers between two processes

Two vLLM processes can [share the work](vllm.md#two-vllm-processes-that-share-the-work): the sender reads the prompt, and the receiver gets the saved context. These four are mistakes that somebody could make there. They do not come from public reports.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| The receiver takes context that was saved for another user | The main promise | Refused in `receive`, at `happens` | Yes, 2 of 35 tests fail |
| The receiver compares only the length of the two texts | The main promise | Refused in `receive`, at `happens` | Yes, 2 of 35 tests fail |
| The sender frees its blocks when the transfer starts | The main promise | Refused in `send`, at `happens` | Yes, 3 of 35 tests fail |
| The sender offers tokens whose context is not written yet | The main promise | Refused in `send`, at `happens` | Yes, 1 of 35 tests fails |

The sender gives a message to the receiver, and the receiver's manager decides whether a request may use it. Besides vLLM's bug 67065 above, we planted these two. They do not come from public reports.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| The manager accepts a message for another user | No message is lost for a wrong request | Refused in `accept`, at `right` | Yes, 2 of 35 tests fail |
| A full memory forgets a used message, and does not count it as used any more | Only once | Refused in `note`, at `kept` | Yes, 1 of 35 tests fails |

[`pair_memory.py`](../vllm_plugin/pair_memory.py) makes three more mistakes in the adapter, which has no proof, and has to notice each one: a failed transfer that counts as good, a transfer that writes to blocks that others may read, and a sender that frees its blocks too early.

## Bugs in new functions, and a transfer without a yes

A rule that is written only for the functions of today says nothing about the next one. In the first two bugs here, somebody adds a new function, and a new kind of message calls it. They do not come from public reports.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| A new function forgets the used messages, to make room for new senders | Only once | Refused in `one`, which handles a message, at `step`: what happened is none of the events | No, all 35 tests pass |
| A new function gives a request the blocks of a cancelled one, although work still reads and writes them | The main promise | Refused in the new function, at `happens` | No, all 35 tests pass |
| A transfer starts although the manager never accepted its message | Only once, and the main promise | Refused in `receive`, at `happens` | Yes, 3 of 35 tests fail |

The tests miss the first two, because no test sends a message that did not exist when somebody wrote the tests.

## Bugs in the sender's yes

After a copy, the receiver asks the sender whether it still held the blocks, and [uses them only after a yes](proofs.md#the-main-promise). These three are mistakes that somebody could make there. They do not come from public reports.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| The sender says yes for a transfer that it knew once, although it freed the blocks since then | The main promise | Refused in `confirm`, at `happens` | Yes, 2 of 35 tests fail |
| The sender says yes, but the transfer does not end there, so a second receiver gets a yes too | The main promise | Refused in `confirm`, at `happens` | Yes, 3 of 35 tests fail |
| The receiver counts a transfer as good as soon as the copy ended, without a yes | The main promise | Refused in `end`, at `happens` | Yes, 2 of 35 tests fail |

## More about the planted bugs

- A hash turns a list into one number, so two lists can share a hash. The tests miss the bug that compares hashes, because none of their texts do.
- Twelve patches also change our proofs, for example because code moved, so that only the broken promise is left.
- Some promises have proofs that we wrote by hand. There, the error has to be at the step that the bug makes false. Four bugs break more than one promise, and the script names all of them.
- A buggy crate has no proof, so the script runs the tests on it in a build without proofs. Those builds show only what the tests catch, and never that the code is correct.
