# The planted bugs

Each patch in [`bugs/`](../bugs) breaks one rule. To count as a refusal, the build has to report exactly one error, in the expected function, and the expected contract has to be among the goals that it lists as unproved. We wrote the proofs of some contracts by hand. For those, the one error has to be in the proof of the expected goal, at the step that the bug makes false. Two bugs break two promises with proofs by hand, so they have two errors each, and the script names both steps. Another one breaks one promise of each kind, and the script names both.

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

The cache has 18 tests, the engine has 14, the server has 15 and the block manager has 23. The first ten bugs are in the cache, the next four in the engine, and the next six in the server. The last sixteen are in the block manager, and the next four sections describe them.

## Real bugs as planted bugs

For each of these eight, we read the public report of a real bug, and its fix if there was one. Then we made the same kind of mistake in our code. They are our versions, and not the code of vLLM or SGLang.

| Real bug | Our version | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|---|
| Two cache entries own the same memory, and removing one frees it ([SGLang issue 49361](https://github.com/sgl-project/sglang/issues/49361)) | A block with two holders counts as idle | No early reuse | Refused in `mark`, at `each-preserved` | Yes, 2 of 23 tests fail |
| A cancelled request leaves blocks that were never filled, and others can find them ([vLLM issue 61768](https://github.com/vllm-project/vllm/issues/61768)) | A block counts as filled when the work on it starts, and not when it ends | Failure is not success | Refused in `begin`, at `honest` | Yes, 8 of 23 tests fail |
| A cancel frees blocks while a transfer still writes to them ([SGLang's post](https://www.lmsys.org/blog/2026-10-26-cf-security/)) | Work stops holding its blocks when its request stops | No early reuse | Refused in `used`, at `jobs-preserved` | Yes, 3 of 23 tests fail |
| A delayed transfer starts from blocks that were already released ([vLLM GHSA-4whr-rc7m-8h52](https://github.com/vllm-project/vllm/security/advisories/GHSA-4whr-rc7m-8h52)) | Work may start for a request that is gone | Late messages | Refused in `begin`, at `honest` | Yes, 2 of 23 tests fail |
| A late "done" for an old transfer finishes a new one ([vLLM GHSA-h27m-wg45-v2gf](https://github.com/vllm-project/vllm/security/advisories/GHSA-h27m-wg45-v2gf)) | Only the last part of a number is compared, so new work can match the number of old work | Late messages | Refused in `job`, at `found` | Yes, 1 of 23 tests fails |
| A rejected request is handled as if its memory was filled ([Cloudflare](https://blog.cloudflare.com/kv-cache-exposure-remediation/)) | Work that failed still counts as written | Failure is not success | Refused in `end`, at its invariant and at `gives_up` | Yes, 1 of 23 tests fails |
| Two texts with the same hash count as equal ([vLLM CVE-2025-25183](https://github.com/advisories/GHSA-rm76-4mrf-v9r8)) | The lookup compares hashes and not tokens | Right content | Refused in `find`, at `right` | No, all 23 tests pass |
| The user is dropped from the lookup ([vLLM GHSA-935w-9g4m-p28p](https://github.com/vllm-project/vllm/security/advisories/GHSA-935w-9g4m-p28p)) | The lookup does not look at the user | Same user | Refused in `find`, at `right` | Yes, 6 of 23 tests fail |

The one test that fails for bugs 25 and 26, and for the last one in the section about two steps at once, is the comparison with the slow version of the rules.

## Bugs in the rule for waiting

These three are mistakes that somebody could make in the rule that lets a request wait for a running one with the same beginning. They do not come from public reports.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| A request also waits for a private request of another user | Right wait | Refused in `will_fill`, at `exact` | Yes, 2 of 23 tests fail |
| A request goes on waiting for work of a cancelled request | Right wait | Refused in `wait`, at `right` | Yes, 2 of 23 tests fail |
| A request gets a block that is not filled yet, and does not wait | Right content | Refused in `look`, at `right` | Yes, 7 of 23 tests fail |

## Bugs in the rule for public text

These two are mistakes that somebody could make in the rule that decides which text all users share. They do not come from public reports.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| A block that begins with public text and goes on with private text counts as public | Only the operator's text | Refused in `public_blocks`, at `right` | Yes, 3 of 23 tests fail |
| The manager compares a request's text with itself, and not with the operator's text, so each request makes its own text public | Only the operator's text | Refused in `start`, at the invariant and at `honest` | Yes, 7 of 23 tests fail |

## Bugs with two steps at once

An engine can start the next step of a request before the last one ended. These three are mistakes that somebody could make in that case. They do not come from public reports.

| Planted bug | Rule that it breaks | Proved build | Do the ordinary tests catch it? |
|---|---|---|---|
| A new step starts where the last finished step stopped, and not where the last planned one stops | One writer | Refused in `begin`, at `honest` | Yes, 2 of 23 tests fail |
| The end of a later step counts for the earlier ones too, which can still write | One writer | Refused in `end`, at its invariant | Yes, 2 of 23 tests fail |
| A step counts as done although its tokens are not known yet | Right content | Refused in `end`, at its invariant and at `only_right` | Yes, 1 of 23 tests fails |

One more mistake is in the test of the adapter, which has no proof: when a request stops, the adapter says that its running steps ended too. [`memory.py`](../vllm_plugin/memory.py) makes this mistake on purpose in each run with two steps at once, and has to notice that a block went to a new use too early.

## More about the planted bugs

A hash turns a list into one number, so two lists can share a hash. The tests miss the second bug because none of their lists do. It is still a real bug: the lists `[3342619368, 1]` and `[1581011689, 2902459122]` share a hash. If the buggy cache holds an entry for the first list and a user asks for the second, it returns that entry. We ran that case by hand, and the correct cache returns nothing. The case is not in the tests, because we found it only after we wrote them, with a search for two lists that share a hash.

Sixteen patches also change our proofs. The second adds a definition and a loop invariant for its new hash function. The eighth bug changes the shape of a loop, so its patch adapts the proof of that loop, and only the broken promise is left. The ninth removes the proof of a promise that the bug makes false. The build then reports that promise, `last`, next to `unused`. The patches of bugs 15, 16, 18 and 19 adapt the server's proofs to code that moved, so that only the false step is left. Those of bugs 22, 23, 26 and 27 do the same for the block manager. The patches of bugs 30 and 31 add a loop, so they also add an invariant for it. Those of bugs 34, 35 and 36 adapt the proofs of the changed conditions, and the one of bug 34 also proves that the invariant still holds.

A buggy crate has no proof, so the script runs the tests on it in a build without proofs. Those builds show only what the tests catch. They are never evidence that the code is correct.
