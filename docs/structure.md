# Structure and names

These are the rules that you cannot see by looking at one file. If a rule makes a change worse, change the rule in the same pull request. Do not make a silent exception.

## Crates

Proved code and code that is only tested never share a crate (a package of code). A reader has to see from the folder what a claim covers.

- A proved crate makes decisions. It gets values and returns values, and never opens a file, a socket or a pipe.
- A program is a thin shell around proved crates. It only does input and output. If it has to decide something about users, memory or requests, move that decision into a proved crate.

Each crate is one folder at the top:

| Kind | Crates |
|---|---|
| Proved | `cache`, `blocks`, `engine`, `server` |
| Only memory safe | `model` |
| Programs | `serve`, `chat`, `plug` |
| Demos and comparisons | `demo`, `story`, `compare` |

Dependencies go in one direction: `cache` and `model`, then `engine`, then `server`, then the programs. `blocks` depends on none of them.

`vllm_plugin` is no crate. It has the Python package for vLLM in `src/`, and its tests next to that. Nothing in it is proved, so it makes no decisions about users.

Do not add folders such as `utils`, `common`, `helpers` or `scripts`. They have no topic, so everything ends up in them. If two crates need the same function, put it in the lower one.

Make a new crate only if it has promises that somebody can state without the rest, or if proved and unproved code would mix. Otherwise add a file. A new proved crate also needs its tests, its name in `plant` and a part `bugs-NAME` in `verify.sh`, the same part in the GitHub workflow, its rules in [the claims](proofs.md), and planted bugs.

## Files

- All contracts that others rely on are in `src/lib.rt`, so that a person can review them in one place.
- `specs/Lib.antt` has the definitions that people have to read and trust. Keep it short, and give each definition a comment in plain words.
- `proofs/` is for the machine. Nobody has to read it to trust the result.
- All ordinary tests are in `src/tests.rt`. A model for tests, such as `blocks/src/slow.rt`, has its own file and shares no code with the crate.

Split a file by topic, and not by length. If a file has more than about 500 lines, look for a second topic. If there is none, leave it whole. Keep a type together with the functions that keep its invariants. A new file is right if you can name it with one ordinary word.

## Names

| Thing | Rule | Example |
|---|---|---|
| Test | A whole sentence that is true | `another_user_finds_nothing` |
| Clause of a contract | One or two words for the promise | `no_influence` |
| Planted bug | The next number, then what goes wrong | `25_late_done_ends_newer_work.patch` |
| Source file | One lowercase word for the topic | `keys.rt` |
| Skill | Verb and object | `write-a-proof` |

- Use whole ordinary words: `request` and not `req`.
- One thing has one name everywhere. A `user` is never also a `tenant`, and a `block` is never also a `page`.
- The users in examples are Ana and Ben. Keys in examples start with `fake-key-`.
- The crate in `cache/` has the name `kvproof`, because it was a project of its own first. It is the only exception.

## Dependencies and data

Prefer no dependency. Ask in an issue before you add one, and pin its version and its checksum. Do not commit files that a command can make again. `reference/` is the exception, because it is evidence from another program.

There is one script for the verification, `verify.sh`. Add a step to it instead of a second script.

## Commits

- A title starts with a verb and says what the project can do now. The text says why, and what is not done.
- Code, its proof, its tests, its planted bug and its claim go in the same pull request.
- A change that moves or renames things does not change behavior too.
