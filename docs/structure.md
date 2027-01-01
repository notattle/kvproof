# Structure and names

These are the rules that you cannot see by looking at one file. If a rule makes a change worse, change the rule in the same pull request. Do not make a silent exception.

## Crates

Proved code and code that is only tested never share a crate (a package of code). A reader has to see from the folder what a claim covers.

- A proved crate makes decisions. It gets values and returns values, and never opens a file, a socket or a pipe.
- A program is a thin shell around proved crates. It only does input and output. If it has to decide something about users, memory or requests, move that decision into a proved crate.

Each crate is one folder at the top:

| Kind | Crate |
|---|---|
| Proved | `blocks`, the block manager |
| Program | `plug`, which connects `blocks` to vLLM |

`vllm_plugin` is no crate. It has the Python package for vLLM in `src/`, and its tests next to that. Nothing in it is proved, so it makes no decisions about users.

Do not add folders such as `utils`, `common`, `helpers` or `scripts`. They have no topic, so everything ends up in them. If two crates need the same function, put it in the lower one.

Make a new crate only if it has promises that somebody can state without the rest, or if proved and unproved code would mix. Otherwise add a file. A new proved crate also needs its tests, a place for its bugs in `plant` in `verify.sh`, its rules in [the claims](proofs.md), and planted bugs.

## Files

- All contracts that others rely on are in `src/lib.rt`, so that a person can review them in one place. Only `manager` and `answer` in `src/read.rt` are public, and `answer` promises that it changes a manager only by the events in `specs/Lib.antt`. `src/once.rt` has the promises about messages that `accept` passes on.
- `specs/Lib.antt` has the definitions that people have to read and trust. Keep it short, and give each definition a comment in plain words.
- `proofs/` is for the machine. Nobody has to read it to trust the result.
- All ordinary tests are in `src/tests.rt`. A model for tests, such as `blocks/src/slow.rt`, has its own file and shares no code with the crate.

Split a file by topic, and not by length. If a file has more than about 500 lines, look for a second topic. If there is none, leave it whole. Keep a type together with the functions that keep its invariants. A new file is right if you can name it with one ordinary word.

## Promises

Few general promises are better than many special ones. A person has to read each promise to trust it, and a special one stops only the mistake that somebody already knew.

- State what must be true for the user, and not how one bug happened. "No message is used twice" is a good promise. "A request with two answers uses a message once" is not, because the next bug comes another way.
- A promise holds for every input and every order of events. Do not name a bug, a version of vLLM or a feature such as `n` in a contract, a definition or the code of a proved crate. A bug report belongs in the tests, the planted bugs and the documents.
- Put a fact about the state in an invariant. The build then demands it from every function, also from one that somebody adds later. A clause that each function has to repeat protects nothing if the next function leaves it out.
- The [main promise](proofs.md#the-main-promise) is about events. A function that changes a manager promises in `happens` which event it is. If none fits, add an event to `Event`, `Does` and `effect`, and prove in `proofs/System.antt` that it keeps the main promise, for any number of processes. Never make an event wider only to let a function in.
- If a fact compares the state before and after a call, an invariant cannot say it. Then write one definition in `specs/`, use it in every function that changes the state, and prove once that it holds for any number of calls.
- Before you add a promise, look for one that it follows from, or one that you can make more general. If a new promise makes an old one unnecessary, remove the old one in the same pull request, and say there why it follows.
- Put the promise where the harm happens. A promise about an answer is weaker than one about the work that starts after it, because the code between them has no proof.
- A new promise has to refuse at least two different planted bugs. One of them is a mistake in a new function, and not only in the code that is there.

Helper functions need their own clauses for the proof. They are for the machine, and do not count as promises.

## Names

| Thing | Rule | Example |
|---|---|---|
| Test | A whole sentence that is true | `another_user_gets_none_of_them` |
| Clause of a contract | One or two words for the promise | `no_influence` |
| Planted bug | The next number, then what goes wrong | `5_late_done_ends_newer_work.patch` |
| Source file | One lowercase word for the topic | `read.rt` |
| Skill | Verb and object | `write-a-proof` |

- Use whole ordinary words: `request` and not `req`.
- One thing has one name everywhere. A `user` is never also a `tenant`, and a `block` is never also a `page`.
- The users in examples are Ana and Ben.

## Dependencies and data

Prefer no dependency. Ask in an issue before you add one, and pin its version and its checksum. Do not commit files that a command can make again.

There is one script for the verification, `verify.sh`. Add a step to it instead of a second script.

## Commits

- A title starts with a verb and says what the project can do now. The text says why, and what is not done.
- Code, its proof, its tests, its planted bug and its claim go in the same pull request.
- A change that moves or renames things does not change behavior too.
